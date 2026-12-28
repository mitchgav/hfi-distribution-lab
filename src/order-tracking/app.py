import os
import argparse
import pyodbc
from flask import Flask, abort, render_template_string, url_for
from itsdangerous import URLSafeTimedSerializer, BadSignature

app = Flask(__name__)
secret = os.environ.get('HFI_PORTAL_SECRET')
if not secret or len(secret) < 32:
    raise RuntimeError('Set HFI_PORTAL_SECRET to a random secret of at least 32 characters.')
signer = URLSafeTimedSerializer(secret, salt='hfi-order-tracking-v1')

def query(sql, *params):
    connection = pyodbc.connect(os.environ.get('HFI_ERP_CONNECTION', 'DRIVER={ODBC Driver 18 for SQL Server};SERVER=localhost;DATABASE=HfiDistributionLab;Trusted_Connection=yes;TrustServerCertificate=yes;'), timeout=5)
    try:
        cursor = connection.cursor()
        cursor.execute(sql, *params)
        columns = [c[0] for c in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]
    finally:
        connection.close()

@app.after_request
def headers(response):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    return response

STYLE = '''<meta name="viewport" content="width=device-width,initial-scale=1"><style>
*{box-sizing:border-box}body{margin:0;background:#f1f5f9;color:#172b40;font:15px system-ui,sans-serif}header{background:#102b40;color:white;padding:22px max(5vw,20px);font-weight:700;letter-spacing:1px}header span{color:#5eead4}main{max-width:1100px;margin:36px auto;padding:0 20px}h1{font-size:32px;margin:8px 0}h2{font-size:19px}small,.muted{color:#52677a}.card{background:white;border:1px solid #dbe4ec;border-radius:12px;padding:22px;margin:18px 0}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:18px}.grid strong{display:block;margin-top:7px}.pill{display:inline-block;background:#d7f5ee;color:#075e53;border-radius:30px;padding:7px 13px;font-weight:650}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:13px 10px;border-bottom:1px solid #e4ebf1}th{font-size:12px;color:#52677a;text-transform:uppercase}a{color:#087e83}li{margin:12px 0}footer{color:#52677a;margin:28px 0;font-size:13px}</style>'''
PAGE = '''<!doctype html><html lang="en"><head><title>Order {{ order.SalesOrderNumber }} | HFI</title>''' + STYLE + '''</head><body><header>HFI <span> / DISTRIBUTION</span> · Customer portal</header><main><small>ORDER TRACKING / SYNTHETIC DEMONSTRATION</small><h1>{{ order.SalesOrderNumber }}</h1><p>{{ order.CompanyName }}</p><span class="pill">{{ order.Status }}</span><section class="card grid"><div><small>Customer PO</small><strong>{{ order.CustomerPurchaseOrder or '—' }}</strong></div><div><small>Order date</small><strong>{{ order.OrderDate }}</strong></div><div><small>Requested {{ 'pickup' if order.IsCustomerPickup else 'delivery' }}</small><strong>{{ order.RequestedDeliveryDate }}</strong></div><div><small>Destination / mode</small><strong>{{ order.City }}, {{ order.ProvinceState }} · {{ order.ModeCode }}</strong></div></section><section class="card"><h2>Order items</h2><div class="scroll"><table><thead><tr><th>Product</th><th>Ordered</th><th>Shipped</th><th>Outstanding</th><th>Status</th><th>Planned ship</th></tr></thead><tbody>{% for l in lines %}<tr><td><strong>{{ l.ProductName }}</strong><br><small>{{ l.ProductCode }}</small></td><td>{{ l.OrderedQuantity }} {{ l.BaseUnitCode }}</td><td>{{ l.ShippedQuantity }}</td><td>{{ l.OutstandingQuantity }}</td><td>{{ l.Status }}</td><td>{{ l.PlannedShipDate or '—' }}</td></tr>{% endfor %}</tbody></table></div></section><section class="card"><h2>Shipment tracking</h2>{% for s in shipments %}<p><strong>{{ s.ShipmentNumber }}</strong> · {{ s.Status }} · {{ s.CarrierName or 'Customer pickup / unassigned' }}</p><p class="muted">Tracking: {{ s.TrackingNumber or 'Pending' }} | Shipped: {{ s.ActualShipDate or 'Pending' }} | Delivered: {{ s.ActualDeliveryDate or 'Pending' }}</p><ul>{% for e in events if e.ShipmentId == s.ShipmentId %}<li>{{ e.EventDate }} — {{ e.EventType }}: {{ e.EventDescription or '' }}</li>{% endfor %}</ul>{% else %}<p>No shipment has been dispatched yet.</p>{% endfor %}</section><footer>HFI Distribution Lab · Synthetic data · Snapshot: December 28, 2026</footer></main></body></html>'''

@app.get('/')
def home():
    return render_template_string('<!doctype html><html><head><title>HFI tracking</title>'+STYLE+'</head><body><header>HFI / DISTRIBUTION</header><main><h1>Track your order</h1><div class="card">Open the secure tracking link supplied with your order confirmation.</div></main></body></html>')

@app.get('/track/<token>')
def track(token):
    try:
        number = signer.loads(token, max_age=7*86400)
        if not isinstance(number, str): abort(404)
    except BadSignature:
        abort(404)
    orders = query('SELECT SalesOrderId,SalesOrderNumber,CompanyName,CustomerPurchaseOrder,OrderDate,RequestedDeliveryDate,City,ProvinceState,ModeCode,IsCustomerPickup,Status FROM dbo.vw_OrderOverview WHERE SalesOrderNumber=?', number)
    if not orders: abort(404)
    order = orders[0]
    oid = order['SalesOrderId']
    lines = query('SELECT ProductCode,ProductName,BaseUnitCode,OrderedQuantity,ShippedQuantity,OutstandingQuantity,Status,PlannedShipDate FROM dbo.vw_OrderLineFulfilment WHERE SalesOrderId=? ORDER BY LineNumber', oid)
    shipments = query('SELECT s.ShipmentId,s.ShipmentNumber,s.Status,s.TrackingNumber,s.ActualShipDate,s.ActualDeliveryDate,c.CarrierName FROM dbo.Shipments s LEFT JOIN dbo.Carriers c ON c.CarrierId=s.CarrierId WHERE s.SalesOrderId=? ORDER BY s.ShipmentId', oid)
    events = query('SELECT e.ShipmentId,e.EventDate,e.EventType,e.EventDescription FROM dbo.ShipmentEvents e JOIN dbo.Shipments s ON s.ShipmentId=e.ShipmentId WHERE s.SalesOrderId=? ORDER BY e.EventDate DESC', oid)
    return render_template_string(PAGE, order=order, lines=lines, shipments=shipments, events=events)

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--link', help='Generate a seven-day tracking link for an order')
    args = parser.parse_args()
    if args.link:
        if not query('SELECT SalesOrderId FROM dbo.SalesOrders WHERE SalesOrderNumber=?', args.link):
            parser.error('Order not found')
        print('http://127.0.0.1:5050/track/'+signer.dumps(args.link))
    else:
        app.run(host='127.0.0.1', port=5050, debug=False)
