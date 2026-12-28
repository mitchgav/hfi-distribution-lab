"""HFI distribution lab: deterministic backorder analysis, FEFO proposals and exception audit.
No changes to ERP reservations, inventory or order statuses are made by this tool.
"""
import argparse
import csv
import io
import os
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal as D

AS_OF = date(2026, 12, 28)
CODES = {
    "CreditHold": "Credit hold",
    "QualityHold": "Order quality hold",
    "ReservationInvalid": "Existing reservation no longer eligible",
    "NoStock": "No available stock",
    "ExpiredStock": "Expired stock",
    "ShelfLifeShortfall": "Insufficient shelf life",
    "QuarantinedStock": "Stock on quality hold",
    "MissingCOA": "Required COA unavailable",
    "InsufficientEligibleStock": "Insufficient eligible quantity",
    "SingleLotRequired": "Single-lot requirement",
    "InboundLate": "Inbound arrival too late",
    "InboundUnconfirmed": "Inbound arrival unconfirmed",
    "MissedPickup": "Overdue pickup",
    "AllocationRequired": "Eligible stock awaiting allocation",
}
ACTIVE = ("Open","Backorder","Allocated","Ready to Ship","Credit Hold","Quality Hold","Partially Shipped")
ZERO = D(0)

def rows(cur, sql, *params):
    cur.execute(sql, *params)
    columns = [c[0] for c in cur.description]
    return [dict(zip(columns,r)) for r in cur.fetchall()]

def connect():
    import pyodbc
    return pyodbc.connect(os.environ.get("HFI_ERP_CONNECTION",
        "DRIVER={ODBC Driver 18 for SQL Server};SERVER=localhost;DATABASE=HfiDistributionLab;Trusted_Connection=yes;TrustServerCertificate=yes;"),
        timeout=8, autocommit=False)

def load(cur):
    lines = rows(cur, """
        SELECT f.*,o.CompanyName,o.CreditHold,o.IsCustomerPickup,o.AllowPartialShipment,
          o.OrderDate,o.ModeCode, COALESCE(c.RequiresSingleLot,0) AS RequiresSingleLot,
          COALESCE(c.RequiresCertificateOfAnalysis,0) AS RequiresCOA
        FROM dbo.vw_OrderLineFulfilment f
        JOIN dbo.vw_OrderOverview o ON o.SalesOrderId=f.SalesOrderId
        LEFT JOIN dbo.CustomerProductRequirements c
          ON c.CustomerId=f.CustomerId AND c.ProductId=f.ProductId
        WHERE f.OrderStatus IN ('Open','Backorder','Allocated','Ready to Ship','Credit Hold','Quality Hold','Partially Shipped')
          AND f.Status NOT IN ('Cancelled','Closed','Shipped') AND f.OutstandingQuantity>0
        ORDER BY f.PlannedShipDate,o.OrderDate,f.SalesOrderLineId
    """)
    stock = rows(cur, """
        SELECT i.*, CAST(CASE WHEN EXISTS (
          SELECT 1 FROM dbo.LotQualityDocuments d WHERE d.LotId=i.LotId AND d.DocumentType IN ('COA','Certificate of Analysis') AND d.ReceivedDate<=?
        ) THEN 1 ELSE 0 END AS bit) AS HasCOA
        FROM dbo.vw_InventoryAvailability i
        WHERE i.QuantityOnHand>0
    """,AS_OF)
    reservations = rows(cur, """
        SELECT r.SalesOrderLineId,r.WarehouseId,r.ProductId,r.LotId,r.ReservedQuantity
        FROM dbo.InventoryReservations r
        JOIN dbo.SalesOrderLines l ON l.SalesOrderLineId=r.SalesOrderLineId
        JOIN dbo.SalesOrders o ON o.SalesOrderId=l.SalesOrderId
        WHERE r.Status='Active' AND o.Status IN ('Open','Backorder','Allocated','Ready to Ship','Credit Hold','Quality Hold','Partially Shipped')
    """)
    inbound = rows(cur, """
        SELECT a.SalesOrderLineId,a.AllocatedQuantity,i.PurchaseOrderNumber,i.ConfirmedArrivalDate
        FROM dbo.OrderSupplyAllocations a JOIN dbo.vw_InboundSupply i ON i.PurchaseOrderLineId=a.PurchaseOrderLineId
        WHERE a.Status='Expected' ORDER BY i.ConfirmedArrivalDate,i.PurchaseOrderNumber
    """)
    cal = {r["CalendarDate"] for r in rows(cur,"SELECT CalendarDate FROM dbo.BusinessCalendar WHERE IsBusinessDay=1")}
    return lines, stock, reservations, inbound, cal

def target_date(line, cal):
    """Use requested delivery OR earliest feasible arrival, whichever is later."""
    day = max(AS_OF, line["PlannedShipDate"] or AS_OF)
    while day not in cal:
        day += timedelta(days=1)
        if day > max(cal): raise ValueError("Business calendar exhausted")
    for _ in range(line["TransitBusinessDays"]):
        day += timedelta(days=1)
        while day not in cal:
            if day > max(cal): raise ValueError("Business calendar exhausted")
            day += timedelta(days=1)
    return max(day, line["RequestedDeliveryDate"])

def analyse(lines, stock, reservations, inbound, cal):
    lots, by_key, free, held, po = {}, defaultdict(list), {}, defaultdict(list), defaultdict(list)
    for s in stock:
        key = (s["WarehouseId"],s["LotId"])
        lots[key] = s
        by_key[s["WarehouseId"],s["ProductId"]].append(s)
        free[key] = max(ZERO,s["AvailableQuantity"])
    for r in reservations: held[r["SalesOrderLineId"]].append(r)
    for p in inbound: po[p["SalesOrderLineId"]].append(p)
    result=[]
    for l in sorted(lines,key=lambda x:(x["PlannedShipDate"] or date.max,x["OrderDate"],x["SalesOrderLineId"])):
        ident=l["SalesOrderLineId"]; target=target_date(l,cal)
        candidates=by_key[l["WarehouseId"],l["ProductId"]]
        own=held[ident]
        need=max(ZERO,l["OutstandingQuantity"]-l["ReservedQuantity"])
        codes={}; plan=[]; action="Review"
        def issue(code,detail): codes[code]=detail
        def eligible(s):
            return (s["QualityStatus"]=="Released" and s["ExpiryDate"]>=target
                and (s["ExpiryDate"]-target).days>=l["MinimumShelfLifeDays"]
                and (not l["RequiresCOA"] or s["HasCOA"]))
        def key(s): return (s["WarehouseId"],s["LotId"])
        reserved_lots={r["LotId"] for r in own}
        invalid=(l["ReservedQuantity"]>l["OutstandingQuantity"] or
                 sum((r["ReservedQuantity"] for r in own),ZERO)!=l["ReservedQuantity"] or
                 (l["RequiresSingleLot"] and len(reserved_lots)>1) or any(
                     (r["WarehouseId"],r["LotId"]) not in lots or
                     not eligible(lots[r["WarehouseId"],r["LotId"]]) or
                     lots[r["WarehouseId"],r["LotId"]]["AvailableQuantity"]<0 for r in own))
        if l["CreditHold"] or l["OrderStatus"]=="Credit Hold":
            issue("CreditHold","Customer or order is on credit hold."); action="Credit review"
        elif l["OrderStatus"]=="Quality Hold" or l["Status"]=="Quality Hold":
            issue("QualityHold","Order or line has an explicit quality hold."); action="Quality review"
        elif invalid:
            issue("ReservationInvalid","An existing reservation fails current eligibility, quantity or single-lot checks."); action="Review reservation"
        elif need==0:
            if l["PlannedShipDate"] is not None and l["PlannedShipDate"]<=AS_OF:
                if l["IsCustomerPickup"] and l["RequestedDeliveryDate"]<AS_OF:
                    issue("MissedPickup","Fully reserved customer pickup is past the requested date."); action="Follow up pickup"
                else: action="Ready for release"
            else: action="Wait for ship date"
        else:
            potential=[s for s in candidates if free[key(s)]>0]
            good=sorted((s for s in potential if eligible(s)),key=lambda s:(s["ExpiryDate"],s["LotId"]))
            if l["RequiresSingleLot"]:
                good=[s for s in good if not reserved_lots or s["LotId"] in reserved_lots]
                single=next((s for s in good if free[key(s)]>=need),None)
                if single: plan=[(single,need)]
                elif good: issue("SingleLotRequired","No single eligible lot can supply the entire remaining quantity.")
            else:
                remaining=need
                for s in good:
                    q=min(remaining,free[key(s)])
                    plan.append((s,q)); remaining-=q
                    if remaining==0: break
                if remaining: plan=[]
            if plan:
                # Virtual reservations prevent competing proposals from double-counting inventory.
                for s,q in plan: free[key(s)]-=q
                issue("AllocationRequired",f"Proposed {need} {l['BaseUnitCode']} from eligible lots; approval required.")
                action="Allocate stock"
            else:
                if not potential: issue("NoStock","No uncommitted stock at the required warehouse after higher-priority proposals.")
                else:
                    if any(s["ExpiryDate"]<AS_OF for s in potential):
                        issue("ExpiredStock","Available stock includes expired lots.")
                    if any(s["ExpiryDate"]>=AS_OF and (s["ExpiryDate"]-target).days<l["MinimumShelfLifeDays"] for s in potential):
                        issue("ShelfLifeShortfall",f"Available lot(s) fail the {l['MinimumShelfLifeDays']}-day requirement at projected arrival {target}.")
                    if any(s["QualityStatus"]!="Released" for s in potential):
                        issue("QuarantinedStock","Available stock includes lots not released by quality.")
                    if l["RequiresCOA"] and any(not s["HasCOA"] for s in potential):
                        issue("MissingCOA","One or more lots lack the required certificate of analysis.")
                    issue("InsufficientEligibleStock",f"Cannot fulfil remaining demand of {need} {l['BaseUnitCode']} from eligible stock.")
                action="Await supply"
            if not plan:
                for p in po[ident]:
                    eta=p["ConfirmedArrivalDate"]
                    if eta is None:
                        issue("InboundUnconfirmed","At least one linked purchase order has no confirmed ETA.")
                    elif l["PlannedShipDate"] and eta>l["PlannedShipDate"]:
                        issue("InboundLate",f"Linked PO {p['PurchaseOrderNumber']} arrives {eta}, after planned shipment.")
        result.append(dict(line=l,target=target,need=need,action=action,issues=codes,
            plan=[dict(lot=s["LotNumber"],lot_id=s["LotId"],expiry=s["ExpiryDate"],qty=q,
                       shelf=(s["ExpiryDate"]-target).days) for s,q in plan],
            inbound=po[ident]))
    # Non-partial orders cannot be released until every active line is ready.
    by_order=defaultdict(list)
    for r in result: by_order[r["line"]["SalesOrderId"]].append(r)
    for group in by_order.values():
        if not group[0]["line"]["AllowPartialShipment"] and not all(r["action"]=="Ready for release" for r in group):
            for r in group:
                if r["action"]=="Ready for release": r["action"]="Wait for complete order"
    return result

def scan(persist=False):
    cn=connect()
    try:
        cur=cn.cursor()
        cur.execute("""SET NOCOUNT ON; SET XACT_ABORT ON; SET QUOTED_IDENTIFIER ON;
            SET ANSI_NULLS ON; SET ANSI_PADDING ON; SET ANSI_WARNINGS ON;
            SET ARITHABORT ON; SET CONCAT_NULL_YIELDS_NULL ON; SET NUMERIC_ROUNDABORT OFF;
            SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;""")
        if persist:
            cur.execute("""IF @@TRANCOUNT=0 BEGIN TRANSACTION;
                DECLARE @r int; EXEC @r=sys.sp_getapplock @Resource='HFI-FulfilmentScan',
                @LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
                SELECT @r;""")
            if cur.fetchone()[0]<0: raise RuntimeError("Another exception scan is running")
        result=analyse(*load(cur)); counts={}
        if persist:
            detections=[(r["line"]["SalesOrderLineId"],code,detail[:500]) for r in result for code,detail in r["issues"].items()]
            cur.execute("CREATE TABLE #Detected (SalesOrderLineId int NOT NULL,ExceptionType varchar(50) NOT NULL,Description nvarchar(500) NOT NULL,PRIMARY KEY(SalesOrderLineId,ExceptionType))")
            if detections: cur.executemany("INSERT INTO #Detected VALUES (?,?,?)",detections)
            placeholders=",".join("?" for _ in CODES)
            cur.execute(f"""UPDATE e SET Status='Resolved',ResolvedAt=SYSUTCDATETIME()
                FROM dbo.FulfilmentExceptions e
                WHERE e.Status='Open' AND e.ExceptionType IN ({placeholders})
                AND NOT EXISTS (SELECT 1 FROM #Detected d WHERE d.SalesOrderLineId=e.SalesOrderLineId AND d.ExceptionType=e.ExceptionType);
                SELECT @@ROWCOUNT;""",*CODES)
            counts["resolved"]=cur.fetchone()[0]
            cur.execute("""UPDATE e SET Description=d.Description FROM dbo.FulfilmentExceptions e
                JOIN #Detected d ON d.SalesOrderLineId=e.SalesOrderLineId AND d.ExceptionType=e.ExceptionType
                WHERE e.Status='Open' AND e.Description<>d.Description;
                SELECT @@ROWCOUNT;""")
            counts["updated"]=cur.fetchone()[0]
            cur.execute("""INSERT INTO dbo.FulfilmentExceptions (SalesOrderLineId,ExceptionType,Description,Status)
                SELECT d.SalesOrderLineId,d.ExceptionType,d.Description,'Open' FROM #Detected d
                WHERE NOT EXISTS (SELECT 1 FROM dbo.FulfilmentExceptions e
                    WHERE e.SalesOrderLineId=d.SalesOrderLineId AND e.ExceptionType=d.ExceptionType AND e.Status IN ('Open','Dismissed'));
                SELECT @@ROWCOUNT;""")
            counts["inserted"]=cur.fetchone()[0]
            counts["detected"]=len(detections)
            cn.commit()
        else: cn.rollback()
        return result,counts
    except BaseException:
        cn.rollback(); raise
    finally: cn.close()

def self_test():
    cal={AS_OF+timedelta(days=i) for i in range(60) if (AS_OF+timedelta(days=i)).weekday()<5}
    def line(i,**kw):
        return dict(SalesOrderLineId=i,SalesOrderId=i,WarehouseId=1,ProductId=1,
            PlannedShipDate=AS_OF,OrderDate=AS_OF,RequestedDeliveryDate=AS_OF,
            TransitBusinessDays=0,OutstandingQuantity=D(50),ReservedQuantity=ZERO,
            MinimumShelfLifeDays=90,RequiresCOA=False,RequiresSingleLot=False,CreditHold=False,
            OrderStatus="Open",Status="Open",IsCustomerPickup=False,AllowPartialShipment=True,
            BaseUnitCode="KG",**{}) | kw
    def lot(i,**kw):
        return dict(LotId=i,LotNumber=f"LOT-{i}",WarehouseId=1,ProductId=1,AvailableQuantity=D(50),
            QualityStatus="Released",ExpiryDate=AS_OF+timedelta(days=365),HasCOA=True) | kw
    a=analyse([line(1),line(2)], [lot(1)], [], [], cal)
    assert a[0]["action"]=="Allocate stock" and a[1]["action"]=="Await supply"
    a=analyse([line(1)], [lot(1,ExpiryDate=AS_OF+timedelta(days=30))], [], [], cal)
    assert "ShelfLifeShortfall" in a[0]["issues"]
    a=analyse([line(1,CreditHold=True)], [lot(1)], [], [], cal)
    assert "CreditHold" in a[0]["issues"] and not a[0]["plan"]
    a=analyse([line(1,ReservedQuantity=D(50))], [lot(1,AvailableQuantity=ZERO)],
              [dict(SalesOrderLineId=1,WarehouseId=1,ProductId=1,LotId=1,ReservedQuantity=D(50))], [], cal)
    assert a[0]["action"]=="Ready for release"
    a=analyse([line(1,RequiresSingleLot=True,OutstandingQuantity=D(80))], [lot(1),lot(2)], [], [], cal)
    assert "SingleLotRequired" in a[0]["issues"] and not a[0]["plan"]
    a=analyse([line(1)], [lot(1,QualityStatus="Quarantine")], [], [], cal)
    assert "QuarantinedStock" in a[0]["issues"]
    a=analyse([line(1,RequiresCOA=True)], [lot(1,HasCOA=False)], [], [], cal)
    assert "MissingCOA" in a[0]["issues"]
    print("PASS: Seven fulfilment rule self-tests.")

def run_web():
    from flask import Flask, render_template_string, request, redirect, url_for, Response
    app=Flask(__name__)
    page="""<!doctype html><html lang="en"><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>HFI Fulfilment Control</title><style>
    *{box-sizing:border-box}body{margin:0;background:#f1f5f9;color:#172b40;font:14px system-ui,sans-serif}header{background:#102b40;color:white;padding:20px 4%;font-weight:700;letter-spacing:.5px}header span{color:#5eead4}main{max-width:1500px;margin:30px auto;padding:0 24px}h1{font-size:29px;margin:8px 0}h2{font-size:18px}small,.muted{color:#52677a}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:12px;margin:20px 0}.card,section{background:white;border:1px solid #dbe4ec;border-radius:10px;padding:18px}.metric{font-size:28px;font-weight:700;color:#0d6771}.toolbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:14px 0}button,.btn{background:#087e83;color:white;border:0;padding:10px 15px;border-radius:6px;text-decoration:none;cursor:pointer;font-weight:600}input,select{padding:9px;border:1px solid #b5c4d0;border-radius:6px}table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:12px 9px;border-bottom:1px solid #e3eaf0;vertical-align:top}th{font-size:11px;text-transform:uppercase;color:#52677a}.scroll{overflow:auto}.tag{display:inline-block;border-radius:20px;background:#e6f3f1;color:#075e53;padding:4px 9px;font-size:12px;font-weight:650}.warn{background:#fff2da;color:#8a540b}.notice{padding:12px;background:#e1f3ec;border-radius:8px;margin:12px 0}.issue{margin:4px 0;font-size:12px;color:#8a540b}a{color:#087e83}footer{margin:22px 0;color:#52677a}</style></head><body>
    <header>HFI <span>/ DISTRIBUTION</span> · Fulfilment Control</header><main><small>OPERATIONS / SYNTHETIC ERP · DECEMBER 28, 2026</small><h1>Intelligent backorder management</h1>
    <p class="muted">Priority by planned shipment date. FEFO allocation proposals use a shared virtual stock balance.</p>
    <div class="grid">{% for name,value in metrics %}<div class="card"><small>{{name}}</small><div class="metric">{{value}}</div></div>{% endfor %}</div>
    {% if receipt %}<div class="notice">{{receipt}}</div>{% endif %}
    <section><div class="toolbar"><form method="post" action="/scan"><button>Scan &amp; record exceptions</button></form><a class="btn" href="/export">Export analysis CSV</a><span class="muted">No inventory or order status changes.</span></div>
    <form class="toolbar"><input name="order" value="{{order}}" placeholder="Search order / product / customer"><select name="action"><option value="">All actions</option>{% for a in actions %}<option {% if a==action %}selected{% endif %}>{{a}}</option>{% endfor %}</select><select name="issue"><option value="">All exception types</option>{% for k,v in codes.items() %}<option value="{{k}}" {% if k==issue %}selected{% endif %}>{{v}}</option>{% endfor %}</select><button>Filter</button><a href="/">Reset</a></form>
    <p>Demo orders: {% for i in range(8001,8010) %}<a href="/?order=SO-{{'%06d'|format(i)}}">{{'%06d'|format(i)}}</a> &nbsp;{% endfor %}</p>
    <h2>Fulfilment work queue</h2><p class="muted">Showing {{visible|length}} of {{total}} matching lines.</p><div class="scroll"><table><thead><tr><th>Order / customer</th><th>Product</th><th>Outstanding / reserved</th><th>Ship / projected arrival</th><th>Action &amp; exceptions</th><th>Proposed lots / supply</th></tr></thead><tbody>
    {% for r in visible %}{% set l=r.line %}<tr><td><strong>{{l.SalesOrderNumber}} · {{l.LineNumber}}</strong><br><small>{{l.CompanyName}}</small></td><td>{{l.ProductCode}}<br><small>{{l.ProductName}}</small></td><td>{{l.OutstandingQuantity}} {{l.BaseUnitCode}}<br><small>{{l.ReservedQuantity}} reserved</small></td><td>{{l.PlannedShipDate or 'Unscheduled'}}<br><small>{{r.target}}</small></td><td><span class="tag {% if r.action in ['Await supply','Credit review','Quality review','Review reservation','Follow up pickup'] %}warn{% endif %}">{{r.action}}</span>{% for k,v in r.issues.items() %}<div class="issue"><strong>{{codes[k]}}</strong><br>{{v}}</div>{% endfor %}</td><td>{% for p in r.plan %}<strong>{{p.lot}}</strong> · {{p.qty}}<br><small>{{p.shelf}} days remaining at delivery</small><br>{% endfor %}{% for p in r.inbound %}<div><small>PO {{p.PurchaseOrderNumber}} · ETA {{p.ConfirmedArrivalDate or 'TBD'}} · {{p.AllocatedQuantity}} expected</small></div>{% endfor %}</td></tr>{% else %}<tr><td colspan="6">No matching lines.</td></tr>{% endfor %}</tbody></table></div></section><footer>HFI Distribution Lab · Recommendations only · Local synthetic demonstration</footer></main></body></html>"""
    @app.after_request
    def headers(r):
        r.headers["Cache-Control"]="no-store"; r.headers["X-Content-Type-Options"]="nosniff"; return r
    @app.get("/")
    def home():
        data,_=scan(); action=request.args.get("action",""); issue=request.args.get("issue",""); order=request.args.get("order","").strip()
        counts=Counter(r["action"] for r in data); matches=[r for r in data if
            (not action or r["action"]==action) and (not issue or issue in r["issues"]) and
            (not order or order.casefold() in " ".join(str(r["line"][k]) for k in ("SalesOrderNumber","ProductCode","CompanyName")).casefold())]
        return render_template_string(page,visible=matches[:150],total=len(matches),actions=sorted(counts),
            action=action,issue=issue,order=order,codes=CODES,receipt=request.args.get("receipt",""),
            metrics=[("Active lines",len(data)),("Await supply",counts["Await supply"]),
                ("Allocate stock",counts["Allocate stock"]),("Ready for release",counts["Ready for release"]),
                ("Exception events",sum(len(r["issues"]) for r in data))])
    @app.post("/scan")
    def persist():
        _,c=scan(True)
        return redirect(url_for("home",receipt=f"Scan saved: {c['detected']} detected, {c['inserted']} new, {c['updated']} updated, {c['resolved']} resolved."))
    @app.get("/export")
    def export():
        data,_=scan(); out=io.StringIO(); writer=csv.writer(out)
        writer.writerow(["Order","Line","Customer","Product","Outstanding","Reserved","Unit","Planned ship","Projected arrival","Action","Exception codes","Proposed lots"])
        for r in data:
            l=r["line"]
            writer.writerow([l["SalesOrderNumber"],l["LineNumber"],l["CompanyName"],l["ProductCode"],l["OutstandingQuantity"],l["ReservedQuantity"],l["BaseUnitCode"],
                l["PlannedShipDate"],r["target"],r["action"],"; ".join(r["issues"]),"; ".join(f"{p['lot']}:{p['qty']}" for p in r["plan"])])
        return Response(out.getvalue(),mimetype="text/csv",headers={"Content-Disposition":"attachment; filename=fulfilment-analysis.csv"})
    app.run(host="127.0.0.1",port=5052,debug=False)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test",action="store_true")
    parser.add_argument("--scan",action="store_true",help="Persist exceptions and exit")
    args=parser.parse_args()
    if args.self_test:self_test()
    elif args.scan:
        result,counts=scan(True)
        print("Analysed lines:",len(result))
        print("Actions:",dict(Counter(r["action"] for r in result)))
        print("Exceptions:",dict(Counter(code for r in result for code in r["issues"])))
        print("Audit:",counts)
    else:run_web()
