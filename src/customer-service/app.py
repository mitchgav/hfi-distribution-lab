import os, io
from decimal import Decimal
from email.message import EmailMessage
from xml.sax.saxutils import escape
import pyodbc
from flask import Flask, request, render_template_string, abort, send_file
from itsdangerous import URLSafeTimedSerializer
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors
app=Flask(__name__)
ASOF='2026-12-28'

def query(sql,*args):
    cn=pyodbc.connect(os.getenv('HFI_ERP_CONNECTION','DRIVER={ODBC Driver 18 for SQL Server};SERVER=localhost;DATABASE=HfiDistributionLab;Trusted_Connection=yes;TrustServerCertificate=yes;'),timeout=5)
    try:
        cur=cn.cursor(); cur.execute(sql,*args); cols=[x[0] for x in cur.description]
        return [dict(zip(cols,r)) for r in cur.fetchall()]
    finally: cn.close()

def load(number):
    rows=query('SELECT * FROM dbo.vw_OrderOverview WHERE SalesOrderNumber=?',number)
    if not rows: abort(404)
    o=rows[0]; oid=o['SalesOrderId']
    lines=query('SELECT * FROM dbo.vw_OrderLineFulfilment WHERE SalesOrderId=? ORDER BY LineNumber',oid)
    contacts=query('SELECT TOP 1 Email FROM dbo.CustomerContacts WHERE CustomerId=? AND Email IS NOT NULL ORDER BY ContactId',o['CustomerId'])
    inbound=query('SELECT f.ProductCode,i.PurchaseOrderNumber,i.ConfirmedArrivalDate,i.RequestedArrivalDate,a.AllocatedQuantity,s.CompanyName FROM dbo.OrderSupplyAllocations a JOIN dbo.vw_OrderLineFulfilment f ON f.SalesOrderLineId=a.SalesOrderLineId JOIN dbo.vw_InboundSupply i ON i.PurchaseOrderLineId=a.PurchaseOrderLineId JOIN dbo.Suppliers s ON s.SupplierId=i.SupplierId WHERE f.SalesOrderId=? AND a.Status=\'Expected\' ORDER BY i.PurchaseOrderNumber',oid)
    return o,lines,contacts[0]['Email'] if contacts else '',inbound

def link(number):
    secret=os.getenv('HFI_PORTAL_SECRET','')
    if len(secret)<32:return ''
    return os.getenv('HFI_PORTAL_URL','http://127.0.0.1:5050').rstrip('/')+'/track/'+URLSafeTimedSerializer(secret,salt='hfi-order-tracking-v1').dumps(number)

def pdf(o,lines):
    buf=io.BytesIO(); styles=getSampleStyleSheet(); story=[Paragraph('HFI / DISTRIBUTION',styles['Title']),Paragraph('Order confirmation — synthetic demonstration',styles['Heading2']),Paragraph(escape(o['SalesOrderNumber']+' | '+o['CompanyName']),styles['Normal']),Paragraph(escape('Customer PO: '+str(o['CustomerPurchaseOrder'] or '—')+' | Requested date: '+str(o['RequestedDeliveryDate'])),styles['Normal']),Spacer(1,16)]
    rows=[['Product','Quantity','Unit price','Net amount']]; total=Decimal(0)
    for l in lines:
        net=(l['OrderedQuantity']*l['UnitPrice']).quantize(Decimal('.01'));total+=net
        rows.append([Paragraph(escape(l['ProductCode']+' '+l['ProductName']),styles['Normal']),f"{l['OrderedQuantity']} {l['BaseUnitCode']}",f"{l['UnitPrice']:.4f}",f'{net:,.2f}'])
    rows.append(['Subtotal (before tax/freight)','','',f"{o['CurrencyCode']} {total:,.2f}"])
    t=Table(rows,colWidths=[220,85,85,110],repeatRows=1);t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#102b40')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('VALIGN',(0,0),(-1,-1),'TOP'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#eef4f7')]),('BOTTOMPADDING',(0,0),(-1,-1),9)]));story.append(t)
    SimpleDocTemplate(buf,pagesize=(612,792),leftMargin=50,rightMargin=50).build(story);return buf.getvalue()

MODES={'confirmation':'Order confirmation','status':'Order status inquiry','backorder':'Backorder follow-up','supplier':'Supplier ETA request','pickup':'Missed pickup'}
def draft(o,lines,inbound,mode):
    if mode not in MODES:abort(400)
    if mode=='pickup' and not(o['IsCustomerPickup'] and str(o['RequestedDeliveryDate'])<ASOF and o['Status']=='Ready to Ship'):abort(400,'Order is not an overdue ready-for-pickup order.')
    if mode=='backorder' and not any(l['UnallocatedQuantity']>0 and l['Status']=='Backorder' for l in lines):abort(400,'No backordered lines.')
    if mode=='supplier' and not inbound:abort(400,'No expected inbound allocations.')
    subject=MODES[mode]+' | '+o['SalesOrderNumber']; body=['Hello,','']
    if mode=='supplier':
        body+=['Please confirm the latest expected arrival dates for the following purchase order lines:']+[f"{r['CompanyName']} | {r['PurchaseOrderNumber']} | {r['ProductCode']} | allocated {r['AllocatedQuantity']} | confirmed arrival {r['ConfirmedArrivalDate'] or 'not confirmed'}" for r in inbound]+['Please advise of any changes. This is an internal draft; split by supplier before sending.']
    else:
        body += [f"Regarding order {o['SalesOrderNumber']} (your PO {o['CustomerPurchaseOrder'] or 'not provided'}):",f"Status: {o['Status']}. Requested {'pickup' if o['IsCustomerPickup'] else 'delivery'}: {o['RequestedDeliveryDate']}."]
        if mode=='pickup':body+=['Your order is ready for collection and the requested pickup date has passed. Please confirm a revised pickup date.']
        for l in lines:
            if mode=='backorder' and l['Status']!='Backorder':continue
            body.append(f"{l['ProductCode']} — {l['ProductName']}: ordered {l['OrderedQuantity']} {l['BaseUnitCode']}, shipped {l['ShippedQuantity']}, outstanding {l['OutstandingQuantity']}; {l['Status']}.")
        if mode=='backorder':body+=['We are reviewing replenishment timing and will confirm a revised delivery estimate when available.']
        url=link(o['SalesOrderNumber'])
        if url:body+=['Track your order: '+url]
    return subject,'\n'.join(body+['','Kind regards,','HFI Customer Service (Demo)'])

STYLE='''<style>*{box-sizing:border-box}body{margin:0;background:#eef3f8;color:#172b40;font:15px system-ui}header{background:#102b40;color:white;padding:22px 5%;font-weight:bold}main{max-width:1150px;margin:32px auto;padding:0 20px}section{background:white;border:1px solid #dbe4ec;border-radius:12px;padding:22px;margin:16px 0}a{color:#087e83}button,.btn{display:inline-block;background:#087e83;color:white;border:0;padding:10px 14px;border-radius:6px;text-decoration:none;cursor:pointer}input,select{padding:10px;border:1px solid #aabac8;border-radius:6px}table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:10px;border-bottom:1px solid #e4ebf1}pre{white-space:pre-wrap;font:14px system-ui;line-height:1.6}small{color:#52677a}.actions{display:flex;gap:10px;flex-wrap:wrap}</style>'''
PAGE='''<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>HFI CSR Workstation</title>'''+STYLE+'''</head><body><header>HFI / DISTRIBUTION · CSR Workstation</header><main><small>INTERNAL AUTOMATION / SYNTHETIC DEMO · 2026-12-28</small><h1>Customer service automation</h1><section><form><input name="order" placeholder="SO-008009" value="{{number}}" required><button>Find order</button></form><p>Demo orders: {% for n in ['SO-008001','SO-008008','SO-008009','SO-000001'] %}<a href="/?order={{n}}">{{n}}</a> &nbsp;{% endfor %}</p></section>{% if o %}<section><h2>{{o.SalesOrderNumber}} · {{o.CompanyName}}</h2><p>{{o.Status}} | Customer PO {{o.CustomerPurchaseOrder}} | Requested {{o.RequestedDeliveryDate}}</p><table><tr><th>Product</th><th>Ordered</th><th>Reserved</th><th>Shipped</th><th>Outstanding</th><th>Status</th></tr>{% for l in lines %}<tr><td>{{l.ProductCode}} · {{l.ProductName}}</td><td>{{l.OrderedQuantity}} {{l.BaseUnitCode}}</td><td>{{l.ReservedQuantity}}</td><td>{{l.ShippedQuantity}}</td><td>{{l.OutstandingQuantity}}</td><td>{{l.Status}}</td></tr>{% endfor %}</table></section><section><h2>Automations</h2><div class="actions">{% for k,v in modes.items() %}<a class="btn" href="/?order={{number}}&mode={{k}}">{{v}}</a>{% endfor %}<a class="btn" href="/pdf/{{number}}">Confirmation PDF</a></div>{% if url %}<p><a href="{{url}}" target="_blank" rel="noreferrer">Open signed customer tracking link</a></p>{% else %}<p><small>Set the same HFI_PORTAL_SECRET as the tracking portal to enable links.</small></p>{% endif %}</section>{% if subject %}<section><h2>Email preview</h2><p><strong>{{subject}}</strong></p><pre>{{body}}</pre><a class="btn" href="/email/{{number}}/{{mode}}">Download email draft (.eml)</a></section>{% endif %}{% if inbound %}<section><h2>Internal inbound supply</h2><table><tr><th>PO</th><th>Supplier</th><th>Product</th><th>Expected allocation</th><th>Confirmed arrival</th></tr>{% for r in inbound %}<tr><td>{{r.PurchaseOrderNumber}}</td><td>{{r.CompanyName}}</td><td>{{r.ProductCode}}</td><td>{{r.AllocatedQuantity}}</td><td>{{r.ConfirmedArrivalDate or 'Unconfirmed'}}</td></tr>{% endfor %}</table></section>{% endif %}{% endif %}<small>Read-only ERP access · Drafts only · No email transmission</small></main></body></html>'''
@app.after_request
def headers(r):
    r.headers['Cache-Control']='no-store';r.headers['Referrer-Policy']='no-referrer';r.headers['X-Content-Type-Options']='nosniff';return r
@app.get('/')
def home():
    number=request.args.get('order','').strip();mode=request.args.get('mode','');o=None;lines=[];inbound=[];subject=body=url=''
    if number:
        o,lines,recipient,inbound=load(number);url=link(number)
        if mode:subject,body=draft(o,lines,inbound,mode)
    return render_template_string(PAGE,number=number,o=o,lines=lines,inbound=inbound,subject=subject,body=body,url=url,mode=mode,modes=MODES)
@app.get('/pdf/<number>')
def download_pdf(number):
    o,lines,_,_=load(number);return send_file(io.BytesIO(pdf(o,lines)),mimetype='application/pdf',as_attachment=True,download_name=o['SalesOrderNumber']+'.pdf')
@app.get('/email/<number>/<mode>')
def download_email(number,mode):
    o,lines,recipient,inbound=load(number);subject,body=draft(o,lines,inbound,mode);msg=EmailMessage();msg['Subject']=subject;msg['X-Unsent']='1'
    if mode!='supplier' and recipient:msg['To']=recipient
    msg.set_content(body)
    if mode=='confirmation':msg.add_attachment(pdf(o,lines),maintype='application',subtype='pdf',filename=o['SalesOrderNumber']+'.pdf')
    return send_file(io.BytesIO(msg.as_bytes()),mimetype='message/rfc822',as_attachment=True,download_name=o['SalesOrderNumber']+'-'+mode+'.eml')
if __name__=='__main__':app.run(host='127.0.0.1',port=5051,debug=False)
