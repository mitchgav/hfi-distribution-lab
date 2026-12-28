"""HFI synthetic ERP-WMS integration. Outbox, acknowledgements and stock reconciliation.
The warehouse is simulated; ERP order statuses, inventory and reservations are unchanged.
"""
import argparse
import importlib.util
import json
import os
from collections import Counter
from datetime import date
from decimal import Decimal as D
from pathlib import Path

AS_OF=date(2026,12,28)
ZERO=D(0)

def connect():
    import pyodbc
    return pyodbc.connect(os.getenv("HFI_ERP_CONNECTION",
        "DRIVER={ODBC Driver 18 for SQL Server};SERVER=localhost;DATABASE=HfiDistributionLab;Trusted_Connection=yes;TrustServerCertificate=yes;"),
        timeout=8,autocommit=False)

def rows(cur,sql,*args):
    cur.execute(sql,*args)
    cols=[c[0] for c in cur.description]
    return [dict(zip(cols,r)) for r in cur.fetchall()]

def transaction(operation,write=False):
    cn=connect()
    try:
        cur=cn.cursor()
        cur.execute("""SET NOCOUNT ON; SET XACT_ABORT ON; SET QUOTED_IDENTIFIER ON;
        SET ANSI_NULLS ON; SET ANSI_PADDING ON; SET ANSI_WARNINGS ON; SET ARITHABORT ON;
        SET CONCAT_NULL_YIELDS_NULL ON; SET NUMERIC_ROUNDABORT OFF;
        SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;""")
        if cur.execute("SELECT DB_NAME()").fetchone()[0]!="HfiDistributionLab":
            raise RuntimeError("Incorrect database selected")
        if write:
            cur.execute("""IF @@TRANCOUNT=0 BEGIN TRANSACTION;
                DECLARE @r int; EXEC @r=sys.sp_getapplock @Resource='HFI-WmsIntegration',
                @LockMode='Exclusive', @LockOwner='Transaction', @LockTimeout=10000;
                SELECT @r;""")
            if cur.fetchone()[0]<0: raise RuntimeError("Integration operation is already running")
        result=operation(cur)
        if write: cn.commit()
        else: cn.rollback()
        return result
    except BaseException:
        cn.rollback(); raise
    finally: cn.close()

def rules_module():
    path=Path(__file__).resolve().parents[1]/"backorder-management"/"app.py"
    spec=importlib.util.spec_from_file_location("fulfilment_rules",path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def release_candidates(cur):
    # Apply the richer Python eligibility checks in addition to the SQL release view.
    rules=rules_module()
    evaluated=rules.analyse(*rules.load(cur))
    ready={r["line"]["SalesOrderLineId"]:r for r in evaluated if r["action"]=="Ready for release"}
    candidates=rows(cur,"""
        SELECT q.SalesOrderLineId,q.SalesOrderNumber,q.LineNumber,q.ProductCode,
               q.PlannedShipDate,q.BaseUnitCode,w.WarehouseCode,o.ModeCode,
               r.ReservationId,r.ReservedQuantity,i.LotNumber
        FROM dbo.vw_ShipmentReleaseQueue q
        JOIN dbo.InventoryReservations r ON r.SalesOrderLineId=q.SalesOrderLineId AND r.Status='Active'
        JOIN dbo.InventoryLots i ON i.LotId=r.LotId
        JOIN dbo.Warehouses w ON w.WarehouseId=r.WarehouseId
        JOIN dbo.vw_OrderOverview o ON o.SalesOrderId=q.SalesOrderId
        ORDER BY q.PlannedShipDate,q.SalesOrderNumber,q.LineNumber,r.ReservationId
    """)
    return [dict(r,ProjectedArrival=ready[r["SalesOrderLineId"]]["target"])
            for r in candidates if r["SalesOrderLineId"] in ready]

def payload(r):
    return {
        "event_type":"warehouse.pick.requested",
        "event_id":f"WMS-RES-{r['ReservationId']}",
        "order":r["SalesOrderNumber"],"line":r["LineNumber"],
        "warehouse":r["WarehouseCode"],"product":r["ProductCode"],"lot":r["LotNumber"],
        "quantity":str(r["ReservedQuantity"]),"unit":r["BaseUnitCode"],
        "transport_mode":r["ModeCode"],"planned_ship_date":str(r["PlannedShipDate"]),
        "projected_arrival":str(r["ProjectedArrival"])
    }

def publish(cur):
    candidates=release_candidates(cur)
    existing={r["ReservationId"] for r in rows(cur,"SELECT ReservationId FROM dbo.WmsOutboundRequests")}
    new=0
    for r in candidates:
        if r["ReservationId"] in existing: continue
        data=payload(r)
        cur.execute("""INSERT INTO dbo.WmsOutboundRequests
          (ExternalEventKey,ReservationId,SalesOrderLineId,SalesOrderNumber,WarehouseCode,ProductCode,LotNumber,
           RequestedQuantity,PlannedShipDate,PayloadJson) VALUES (?,?,?,?,?,?,?,?,?,?)""",
          data["event_id"],r["ReservationId"],r["SalesOrderLineId"],r["SalesOrderNumber"],
          r["WarehouseCode"],r["ProductCode"],r["LotNumber"],r["ReservedQuantity"],r["PlannedShipDate"],
          json.dumps(data,ensure_ascii=False))
        existing.add(r["ReservationId"]);new+=1
    return dict(eligible=len(candidates),created=new,skipped=len(candidates)-new)

def simulated_ack(r):
    """Deterministic transport simulator. Some requests intentionally fail."""
    i=r["WmsRequestId"]
    if r["SalesOrderNumber"]=="SO-008009":
        return "Accepted",r["RequestedQuantity"],r["LotNumber"],"Dedicated successful demo"
    if i%11==0: return None
    if i%13==0: return "Rejected",ZERO,r["LotNumber"],"Simulated warehouse rejection"
    if i%7==0: return "Accepted",r["RequestedQuantity"]/D(2),r["LotNumber"],"Simulated short pick"
    if i%5==0: return "Accepted",r["RequestedQuantity"],"WMS-UNEXPECTED-LOT","Simulated wrong lot"
    return "Accepted",r["RequestedQuantity"],r["LotNumber"],"Simulated acknowledgement"

def simulate(cur):
    pending=rows(cur,"""SELECT r.* FROM dbo.WmsOutboundRequests r
        WHERE NOT EXISTS (SELECT 1 FROM dbo.WmsAcknowledgements a WHERE a.WmsRequestId=r.WmsRequestId)
        ORDER BY r.WmsRequestId""")
    new=0;missing=0
    for r in pending:
        a=simulated_ack(r)
        if a is None: missing+=1;continue
        status,qty,lot,detail=a
        cur.execute("""INSERT INTO dbo.WmsAcknowledgements
          (WmsRequestId,ExternalEventKey,AcknowledgementStatus,AcknowledgedQuantity,AcknowledgedLotNumber,Detail)
          VALUES (?,?,?,?,?,?)""",r["WmsRequestId"],f"WMS-ACK-{r['WmsRequestId']}",status,qty,lot,detail)
        new+=1
    # Create a single independent point-in-time WMS snapshot. Synthetic deviations
    # simulate missed receipts and count differences, without altering the ERP.
    count=cur.execute("SELECT COUNT(*) FROM dbo.WmsInventorySnapshot WHERE SnapshotDate=?",AS_OF).fetchone()[0]
    added=0
    if count==0:
        cur.execute("""INSERT INTO dbo.WmsInventorySnapshot (SnapshotDate,WarehouseId,LotId,ProductId,SnapshotQuantity)
          SELECT ?,WarehouseId,LotId,ProductId,
            CASE WHEN LotId%83=0 THEN QuantityOnHand+25
                 WHEN LotId%71=0 AND QuantityOnHand>=25 THEN QuantityOnHand-25
                 ELSE QuantityOnHand END
          FROM dbo.InventoryBalances WHERE LotId%97<>0 AND QuantityOnHand>0;
          SELECT @@ROWCOUNT;""",AS_OF)
        added=cur.fetchone()[0]
    return dict(acknowledged=new,missing=missing,snapshot=added)

def ack_state(r):
    if r["AcknowledgementStatus"] is None: return "Awaiting acknowledgement"
    if r["AcknowledgementStatus"]=="Rejected": return "Rejected"
    if r["AcknowledgedLotNumber"]!=r["LotNumber"]: return "Lot mismatch"
    if r["AcknowledgedQuantity"]!=r["RequestedQuantity"]: return "Quantity mismatch"
    return "Matched"

def inventory_state(erp,wms):
    if erp is None:return "Unexpected WMS lot"
    if wms is None:return "Missing from WMS"
    if erp!=wms:return "Quantity mismatch"
    return "Matched"

def report(cur):
    requests=rows(cur,"""SELECT r.WmsRequestId,r.ExternalEventKey,r.SalesOrderNumber,r.WarehouseCode,
        r.ProductCode,r.LotNumber,r.RequestedQuantity,r.PlannedShipDate,r.PayloadJson,
        a.AcknowledgementStatus,a.AcknowledgedQuantity,a.AcknowledgedLotNumber,a.Detail
        FROM dbo.WmsOutboundRequests r LEFT JOIN dbo.WmsAcknowledgements a ON a.WmsRequestId=r.WmsRequestId
        ORDER BY r.WmsRequestId""")
    for r in requests:r["Reconciliation"]=ack_state(r)
    has_snapshot=cur.execute("SELECT COUNT(*) FROM dbo.WmsInventorySnapshot WHERE SnapshotDate=?",AS_OF).fetchone()[0]>0
    stock=[]
    if has_snapshot:
        stock=rows(cur,"""WITH erp AS (
            SELECT WarehouseId,LotId,ProductId,QuantityOnHand FROM dbo.InventoryBalances WHERE QuantityOnHand>0
          ), wms AS (
            SELECT WarehouseId,LotId,ProductId,SnapshotQuantity FROM dbo.WmsInventorySnapshot WHERE SnapshotDate=?
          )
          SELECT w.WarehouseCode,p.ProductCode,l.LotNumber,e.QuantityOnHand AS ERPQuantity,s.SnapshotQuantity AS WMSQuantity
          FROM erp e FULL OUTER JOIN wms s ON s.WarehouseId=e.WarehouseId AND s.LotId=e.LotId
          JOIN dbo.Warehouses w ON w.WarehouseId=COALESCE(e.WarehouseId,s.WarehouseId)
          JOIN dbo.Products p ON p.ProductId=COALESCE(e.ProductId,s.ProductId)
          JOIN dbo.InventoryLots l ON l.LotId=COALESCE(e.LotId,s.LotId)
          ORDER BY w.WarehouseCode,p.ProductCode,l.LotNumber""",AS_OF)
        for r in stock:
            r["Reconciliation"]=inventory_state(r["ERPQuantity"],r["WMSQuantity"])
            r["Variance"]=(r["WMSQuantity"] or ZERO)-(r["ERPQuantity"] or ZERO)
    return requests,stock,has_snapshot

def self_test():
    r=dict(WmsRequestId=1,SalesOrderNumber="SO-008009",RequestedQuantity=D(250),LotNumber="LOT-A")
    assert simulated_ack(r)[1]==250
    assert simulated_ack(dict(r,WmsRequestId=11,SalesOrderNumber="OTHER")) is None
    for i,kind in [(7,"Quantity mismatch"),(5,"Lot mismatch"),(13,"Rejected"),(1,"Matched")]:
        source=dict(r,WmsRequestId=i,SalesOrderNumber="OTHER")
        status,qty,lot,_=simulated_ack(source)
        assert ack_state(dict(source,AcknowledgementStatus=status,AcknowledgedQuantity=qty,AcknowledgedLotNumber=lot))==kind
    assert ack_state(dict(r,AcknowledgementStatus=None))=="Awaiting acknowledgement"
    assert inventory_state(D(20),D(20))=="Matched"
    assert inventory_state(D(20),None)=="Missing from WMS"
    assert inventory_state(D(20),D(25))=="Quantity mismatch"
    print("PASS: Ten WMS integration and reconciliation assertions.")

def run_web():
    from flask import Flask,request,redirect,url_for,render_template_string,Response,abort
    app=Flask(__name__)
    PAGE="""<!doctype html><html lang="en"><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>HFI WMS Integration</title><style>
    *{box-sizing:border-box}body{margin:0;background:#f1f5f9;color:#172b40;font:14px system-ui,sans-serif}header{background:#102b40;color:white;padding:20px 4%;font-weight:700;letter-spacing:.5px}header span{color:#5eead4}main{max-width:1450px;margin:30px auto;padding:0 24px}h1{font-size:30px;margin:8px 0}h2{font-size:19px}small,.muted{color:#52677a}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:12px;margin:20px 0}.card,section{background:white;border:1px solid #dbe4ec;border-radius:10px;padding:18px;margin-bottom:12px}.metric{font-size:30px;font-weight:700;color:#0d6771}.toolbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:14px 0}button,.btn{background:#087e83;color:white;border:0;padding:10px 15px;border-radius:6px;text-decoration:none;cursor:pointer;font-weight:600}select,input{padding:9px;border:1px solid #b5c4d0;border-radius:6px}table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:12px 9px;border-bottom:1px solid #e3eaf0;vertical-align:top}th{font-size:11px;text-transform:uppercase;color:#52677a}.scroll{overflow:auto}.tag{display:inline-block;border-radius:20px;background:#e6f3f1;color:#075e53;padding:4px 9px;font-size:12px;font-weight:650}.warn{background:#fff2da;color:#8a540b}.notice{padding:12px;background:#e1f3ec;border-radius:8px;margin:12px 0}a{color:#087e83}footer{margin:22px 0;color:#52677a}</style></head><body>
    <header>HFI <span>/ DISTRIBUTION</span> · Systems Integration</header><main><small>ERP → WMS / SYNTHETIC DEMONSTRATION · 2026-12-28</small><h1>Warehouse integration &amp; reconciliation</h1><p class="muted">Validated ERP reservations → durable outbound requests → simulated warehouse acknowledgements → reconciliation.</p>
    <div class="grid">{% for name,n in metrics %}<div class="card"><small>{{name}}</small><div class="metric">{{n}}</div></div>{% endfor %}</div>
    {% if notice %}<p class="notice">{{notice}}</p>{% endif %}
    <section><div class="toolbar"><form method="post" action="/publish"><button>Generate outbound requests</button></form><form method="post" action="/simulate"><button>Simulate WMS response &amp; stock</button></form><a class="btn" href="/outbound.json">Export outbound JSON</a></div><p class="muted">The integration records messages only. No physical inventory, shipment or sales-order status is changed.</p></section>
    <section><h2>Outbound requests and acknowledgements</h2><form class="toolbar"><input name="order" value="{{order}}" placeholder="Sales order"><select name="state"><option value="">All reconciliation states</option>{% for s in states %}<option {% if s==state %}selected{% endif %}>{{s}}</option>{% endfor %}</select><button>Filter</button><a href="/">Reset</a><a href="/?order=SO-008009">Demo SO-008009</a></form><p class="muted">Showing {{visible|length}} of {{total}} records.</p><div class="scroll"><table><thead><tr><th>Order / request</th><th>Warehouse</th><th>Product / lot</th><th>Requested</th><th>Acknowledged</th><th>Reconciliation</th></tr></thead><tbody>{% for r in visible %}<tr><td><strong>{{r.SalesOrderNumber}}</strong><br><small>{{r.ExternalEventKey}}</small></td><td>{{r.WarehouseCode}}</td><td>{{r.ProductCode}}<br><small>{{r.LotNumber}}</small></td><td>{{r.RequestedQuantity}}</td><td>{{r.AcknowledgedQuantity if r.AcknowledgedQuantity is not none else '—'}}<br><small>{{r.AcknowledgedLotNumber or ''}}</small></td><td><span class="tag {% if r.Reconciliation!='Matched' %}warn{% endif %}">{{r.Reconciliation}}</span><br><small>{{r.Detail or ''}}</small> · <a href="/request/{{r.WmsRequestId}}.json">Payload</a></td></tr>{% else %}<tr><td colspan="6">No matching requests. Generate outbound requests to begin.</td></tr>{% endfor %}</tbody></table></div></section>
    <section><h2>Inventory reconciliation</h2>{% if snapshot %}<p>{{stock_total}} warehouse / lot pairs compared. {{stock_issues}} discrepancies. Showing up to 100 exceptions.</p><div class="scroll"><table><thead><tr><th>Warehouse</th><th>Product</th><th>Lot</th><th>ERP on hand</th><th>WMS snapshot</th><th>Difference</th><th>Result</th></tr></thead><tbody>{% for r in stock %}<tr><td>{{r.WarehouseCode}}</td><td>{{r.ProductCode}}</td><td>{{r.LotNumber}}</td><td>{{r.ERPQuantity if r.ERPQuantity is not none else '—'}}</td><td>{{r.WMSQuantity if r.WMSQuantity is not none else '—'}}</td><td>{{r.Variance}}</td><td><span class="tag warn">{{r.Reconciliation}}</span></td></tr>{% endfor %}</tbody></table></div>{% else %}<p class="muted">Generate the simulated WMS response to create an independent inventory snapshot.</p>{% endif %}</section><footer>HFI Distribution Lab · Local demo · No external transport</footer></main></body></html>"""
    @app.after_request
    def headers(r):
        r.headers["Cache-Control"]="no-store";r.headers["X-Content-Type-Options"]="nosniff";return r
    @app.get("/")
    def home():
        req,stock,snapshot=transaction(report)
        c=Counter(r["Reconciliation"] for r in req)
        diffs=[r for r in stock if r["Reconciliation"]!="Matched"]
        state=request.args.get("state","");order=request.args.get("order","").strip()
        matches=[r for r in req if (not state or state==r["Reconciliation"]) and (not order or order.casefold() in r["SalesOrderNumber"].casefold())]
        return render_template_string(PAGE,metrics=[("Outbound requests",len(req)),("Matched",c["Matched"]),("Pending ACK",c["Awaiting acknowledgement"]),
            ("ACK exceptions",len(req)-c["Matched"]-c["Awaiting acknowledgement"]),("Stock differences",len(diffs))],
            notice=request.args.get("notice",""),visible=matches[:200],total=len(matches),stock=diffs[:100],stock_total=len(stock),stock_issues=len(diffs),
            snapshot=snapshot,order=order,state=state,states=sorted(c))
    @app.post("/publish")
    def publish_route():
        x=transaction(publish,True)
        return redirect(url_for("home",notice=f"Eligible reservations: {x['eligible']}, new requests: {x['created']}, duplicate requests skipped: {x['skipped']}."))
    @app.post("/simulate")
    def simulate_route():
        x=transaction(simulate,True)
        return redirect(url_for("home",notice=f"New acknowledgements: {x['acknowledged']}, simulated missing ACKs: {x['missing']}, new stock snapshot rows: {x['snapshot']}."))
    @app.get("/outbound.json")
    def export():
        data=transaction(lambda c:rows(c,"SELECT PayloadJson FROM dbo.WmsOutboundRequests ORDER BY WmsRequestId"))
        return Response(json.dumps([json.loads(r["PayloadJson"]) for r in data],indent=2),mimetype="application/json",headers={"Content-Disposition":"attachment; filename=wms-outbound.json"})
    @app.get("/request/<int:rid>.json")
    def view_payload(rid):
        r=transaction(lambda c:rows(c,"SELECT PayloadJson FROM dbo.WmsOutboundRequests WHERE WmsRequestId=?",rid))
        if not r:abort(404)
        return Response(json.dumps(json.loads(r[0]["PayloadJson"]),indent=2),mimetype="application/json")
    app.run(host="127.0.0.1",port=5053,debug=False)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--publish",action="store_true")
    p.add_argument("--simulate",action="store_true")
    a=p.parse_args()
    if a.self_test:self_test()
    elif a.publish:print(transaction(publish,True))
    elif a.simulate:print(transaction(simulate,True))
    else:run_web()
