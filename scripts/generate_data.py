"""Build a deterministic, fictional distribution ERP snapshot.

Run against an empty HfiDistributionLab schema. No existing data is deleted.
Use --dry-run to generate and validate without connecting to SQL Server.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
import os
import random

AS_OF = date(2026, 12, 28)
START = AS_OF - timedelta(days=730)
RNG = random.Random(42)
D = Decimal
DATA = {}
IDS = {
    "PaymentTerms":"PaymentTermsId", "Employees":"EmployeeId",
    "Customers":"CustomerId", "CustomerAddresses":"AddressId",
    "CustomerContacts":"ContactId", "Suppliers":"SupplierId",
    "Products":"ProductId", "ProductPackaging":"PackagingId",
    "Warehouses":"WarehouseId", "WarehouseLocations":"LocationId",
    "TransportModes":"TransportModeId", "Carriers":"CarrierId",
    "TransitTimeRules":"TransitRuleId", "PurchaseOrders":"PurchaseOrderId",
    "PurchaseOrderLines":"PurchaseOrderLineId", "InventoryLots":"LotId",
    "PurchaseReceipts":"ReceiptId", "PurchaseReceiptLines":"ReceiptLineId",
    "LotQualityDocuments":"DocumentId", "InventoryTransactions":"InventoryTransactionId",
    "SalesOrders":"SalesOrderId", "SalesOrderLines":"SalesOrderLineId",
    "OrderSupplyAllocations":"SupplyAllocationId",
    "InventoryReservations":"ReservationId", "Shipments":"ShipmentId",
    "ShipmentLines":"ShipmentLineId", "ShipmentEvents":"ShipmentEventId",
    "FreightCharges":"FreightChargeId", "SalesInvoices":"SalesInvoiceId",
    "SalesInvoiceLines":"SalesInvoiceLineId", "AccountsReceivable":"ReceivableId",
    "CustomerPayments":"CustomerPaymentId", "SupplierInvoices":"SupplierInvoiceId",
    "SupplierInvoiceLines":"SupplierInvoiceLineId", "AccountsPayable":"PayableId",
    "SupplierPayments":"SupplierPaymentId", "OrderStatusHistory":"HistoryId",
    "FulfilmentExceptions":"ExceptionId",
}
# Parent tables always precede child tables during loading.
TABLES = """
UnitsOfMeasure PaymentTerms Employees Customers CustomerAddresses CustomerContacts
Suppliers Products ProductSuppliers ProductPackaging CustomerProductRequirements
Warehouses WarehouseLocations TransportModes Carriers TransitTimeRules BusinessCalendar
PurchaseOrders PurchaseOrderLines InventoryLots PurchaseReceipts PurchaseReceiptLines
LotQualityDocuments InventoryBalances InventoryTransactions SalesOrders SalesOrderLines
OrderSupplyAllocations InventoryReservations Shipments ShipmentLines ShipmentEvents
FreightCharges SalesInvoices SalesInvoiceLines AccountsReceivable CustomerPayments
CustomerPaymentApplications SupplierInvoices SupplierInvoiceLines AccountsPayable
SupplierPayments SupplierPaymentApplications ExchangeRates OrderStatusHistory FulfilmentExceptions
""".split()
for table in TABLES:
    DATA[table] = []

def add(table, **fields):
    rows = DATA[table]
    if table in IDS:
        fields = {IDS[table]: len(rows)+1, **fields}
    if rows and list(rows[0]) != list(fields):
        raise ValueError(f"Inconsistent columns: {table}")
    rows.append(fields)
    return fields

def row(table, ident):
    return DATA[table][ident-1]

def money(x):
    return D(x).quantize(D("0.01"), rounding=ROUND_HALF_UP)

def dt(day, hour=9):
    return datetime.combine(day, time(hour))

def business(day):
    # Simplified demonstration calendar: weekends and selected fixed holidays.
    return day.weekday() < 5 and (day.month, day.day) not in {(1,1),(7,1),(12,25),(12,26)}

def adjust(day, direction):
    while not business(day):
        day += timedelta(days=direction)
    return day

def shift(day, days):
    step = 1 if days >= 0 else -1
    day = adjust(day, step)
    for _ in range(abs(days)):
        day = adjust(day + timedelta(days=step), step)
    return day

def seq(table, prefix, width=6):
    return f"{prefix}-{len(DATA[table])+1:0{width}d}"

SITES = [("Mississauga","ON"),("Montreal","QC"),("Calgary","AB"),
         ("Vancouver","BC"),("Winnipeg","MB")]
CITIES = SITES + [("Ottawa","ON"),("Quebec City","QC"),("Edmonton","AB"),
                  ("Halifax","NS"),("Saskatoon","SK"),("Fredericton","NB")]
FIRST = ["Alex","Jordan","Morgan","Taylor","Casey","Avery","Riley","Jamie"]
LAST = ["Linden","Brook","Vale","Reed","Sutton","Marsh","Stone","Rowan"]
STEMS = ["Northstar","Cedarline","Silvercrest","Maplegrove","Evergreen","Pinebridge",
         "Harbourstone","Bluewater","Summitfield","Westbrook","Riverbend","Orchard"]
SECTORS = ["Coatings","Plastics","Industrial Materials","Personal Care",
           "Adhesives","Water Treatment","Cleaning Products","Specialty Manufacturing"]
GROUPS = ["Polymer Additive","Surfactant Blend","Coating Resin","Process Aid",
          "Mineral Filler","Pigment Dispersion","Emulsifier","Water Treatment Blend"]
SUPPLIER_PRODUCTS = defaultdict(list)
PRODUCT_SUPPLIER = {}
REQUIREMENTS = {}
ROUTES = {}
STOCK = defaultdict(list)
BALANCES = {}
RECEIPT_DATES = {}
COA = set()
RESERVED = defaultdict(Decimal)
PENDING = defaultdict(Decimal)

def master_data():
    for code, desc in [("KG","Kilogram"),("L","Litre"),("EA","Each")]:
        add("UnitsOfMeasure", UnitCode=code, Description=desc)
    for days in (0,15,30,45,60):
        add("PaymentTerms", TermsCode=f"NET{days}", Description=f"Net {days} days", NetDays=days)
    for i in range(1,41):
        dept = "Customer Service" if i <= 15 else "Sales" if i <= 25 else "Purchasing" if i <= 32 else "Operations"
        add("Employees", EmployeeNumber=f"EMP-{i:03}", FirstName=RNG.choice(FIRST),
            LastName=RNG.choice(LAST), Department=dept, Email=f"employee{i}@hfi-demo.example.invalid", IsActive=True)
    for i in range(1,501):
        city, province = RNG.choice(CITIES)
        add("Customers", CustomerNumber=f"CUST-{i:05}",
            CompanyName=f"{RNG.choice(STEMS)} {RNG.choice(SECTORS)} {i:03} (Demo)",
            Industry=RNG.choice(SECTORS), PaymentTermsId=RNG.randint(2,5),
            AssignedCsrId=RNG.randint(1,15), SalesRepresentativeId=RNG.randint(16,25),
            CreditLimit=D(RNG.randint(5,100)*10000), CurrencyCode="CAD",
            MinimumShelfLifeDays=RNG.choice([30,60,90,120,180]), CreditHold=i % 37 == 0,
            IsActive=True)
        add("CustomerAddresses", CustomerId=i, AddressType="Both",
            AddressLine1=f"{100+i} Fictional Commerce Way", AddressLine2=None,
            City=city, ProvinceState=province, PostalCode="X0X 0X0", CountryCode="CA")
        add("CustomerContacts", CustomerId=i, ContactName=f"{RNG.choice(FIRST)} {RNG.choice(LAST)}",
            Email=f"buyer{i}@customer{i}.example.invalid", Phone=None, ContactRole="Purchasing")
    # Special scenario customers have a known 90-day rule and no credit hold (except the hold scenario).
    for i in range(1,9):
        row("Customers",i)["MinimumShelfLifeDays"] = 90
        row("Customers",i)["CreditHold"] = i == 7
    for i in range(1,101):
        add("Suppliers", SupplierNumber=f"SUP-{i:04}",
            CompanyName=f"{RNG.choice(STEMS)} Specialty Supply {i:03} (Demo)",
            PaymentTermsId=RNG.randint(2,5), CurrencyCode="CAD", CountryCode="CA", IsActive=True)
    for i in range(1,751):
        supplier = (i-1)%100+1
        category = RNG.choice(GROUPS)
        cost = D(RNG.randint(200,2500))/100
        add("Products", ProductCode=f"PRD-{i:05}", ProductName=f"{category} Grade {i:04} (Demo)",
            ProductCategory=category, BaseUnitCode="KG", StandardShelfLifeDays=RNG.choice([365,540,730,1095]),
            StandardCost=cost, StandardSellingPrice=money(cost*D("1.35")),
            IsLotControlled=True, IsHazardous=False, IsActive=True)
        PRODUCT_SUPPLIER[i] = supplier
        if i <= 742:
            SUPPLIER_PRODUCTS[supplier].append(i)
        add("ProductSuppliers", ProductId=i, SupplierId=supplier,
            SupplierProductCode=f"S-{supplier:03}-{i:04}", LeadTimeDays=RNG.randint(5,45), IsPreferred=True)
        for kind, qty in (("Bag",25),("Drum",200),("Tote",1000)):
            add("ProductPackaging", ProductId=i, PackagingType=kind, QuantityPerPackage=D(qty))
    for _ in range(900):
        key = (RNG.randint(9,500), RNG.randint(1,742))
        if key not in REQUIREMENTS:
            days = RNG.choice([60,90,180,270])
            requirement = add("CustomerProductRequirements", CustomerId=key[0], ProductId=key[1],
                MinimumShelfLifeDays=days, RequiresCertificateOfAnalysis=RNG.random()<.3,
                RequiresSingleLot=RNG.random()<.25)
            REQUIREMENTS[key] = requirement
    for i,(city, province) in enumerate(SITES,1):
        add("Warehouses", WarehouseCode=f"WH-{i:02}", WarehouseName=f"{city} Distribution Centre",
            City=city, ProvinceState=province, CountryCode="CA", IsActive=True)
        for n in range(1,21):
            add("WarehouseLocations", WarehouseId=i, LocationCode=f"A-{n:03}", LocationType="Storage")
    for code, desc, pickup in (("LTL","Less than truckload",False),("FTL","Full truckload",False),
                              ("PARCEL","Parcel",False),("PICKUP","Customer pickup",True)):
        add("TransportModes", ModeCode=code, Description=desc, IsCustomerPickup=pickup)
    for i in range(1,11):
        add("Carriers", CarrierCode=f"CAR-{i:03}", CarrierName=f"Demo Freight {i:02}", IsActive=True)
    for w, (_, source) in enumerate(SITES,1):
        for m in range(1,5):
            for province in sorted({p for _,p in CITIES}):
                days = 0 if m==4 else (1 if source==province else (2 if m==2 else 4))
                ROUTES[w,m,province] = days
                add("TransitTimeRules", WarehouseId=w, TransportModeId=m,
                    DestinationProvinceState=province, DestinationCountryCode="CA", TransitBusinessDays=days)
    day = START-timedelta(days=120)
    while day <= AS_OF+timedelta(days=180):
        add("BusinessCalendar", CalendarDate=day, IsBusinessDay=business(day),
            HolidayName="Demo holiday" if day.weekday()<5 and not business(day) else None)
        day += timedelta(days=1)
    for i in range(25):
        month = START.year*12 + START.month-1+i
        day = date(month//12, month%12+1, 1)
        add("ExchangeRates", RateDate=day, CurrencyCode="CAD", RateToCAD=D("1"))
        add("ExchangeRates", RateDate=day, CurrencyCode="USD", RateToCAD=D("1.35"))

def ledger(w, lot, product, day, kind, qty, reference):
    add("InventoryTransactions", WarehouseId=w, LotId=lot, ProductId=product,
        TransactionDate=dt(day, 10 if kind=="Receipt" else 15), TransactionType=kind,
        QuantityChange=D(qty), ReferenceNumber=reference,
        ExternalEventKey=seq("InventoryTransactions","INV-EVT",8))

def receive(po, line, receipt, qty, manufacturing, expiry, quality="Released", coa=True):
    p, w = line["ProductId"], line["WarehouseId"]
    day = receipt["ReceiptDate"]
    lot = add("InventoryLots", ProductId=p, SupplierId=po["SupplierId"],
        LotNumber=seq("InventoryLots","LOT",7), ManufacturingDate=manufacturing,
        ExpiryDate=expiry, QualityStatus=quality)
    lid = lot["LotId"]
    add("PurchaseReceiptLines", ReceiptId=receipt["ReceiptId"],
        PurchaseOrderLineId=line["PurchaseOrderLineId"], ProductId=p, LotId=lid,
        ReceivedQuantity=D(qty))
    balance = add("InventoryBalances", WarehouseId=w, LotId=lid, ProductId=p, QuantityOnHand=D(qty))
    BALANCES[w,lid] = balance
    STOCK[w,p].append(lid)
    RECEIPT_DATES[lid] = day
    if coa:
        COA.add(lid)
        add("LotQualityDocuments", LotId=lid, DocumentType="COA",
            DocumentReference=f"DEMO-COA-{lid:07}", ReceivedDate=day)
    ledger(w,lid,p,day,"Receipt",qty,receipt["ReceiptNumber"])

def supplier_invoice(po, received, day):
    invoice_day = min(AS_OF, day+timedelta(days=2))
    inv = add("SupplierInvoices", PurchaseOrderId=po["PurchaseOrderId"],
        InvoiceNumber=seq("SupplierInvoices","SI"), InvoiceDate=invoice_day, CurrencyCode="CAD")
    total = D(0)
    for line, qty in received:
        tax = money(qty*line["UnitCost"]*D(".13"))
        total += money(qty*line["UnitCost"])+tax
        add("SupplierInvoiceLines", SupplierInvoiceId=inv["SupplierInvoiceId"],
            PurchaseOrderLineId=line["PurchaseOrderLineId"], Quantity=D(qty),
            UnitCost=line["UnitCost"], TaxAmount=tax)
    due = invoice_day+timedelta(days=row("PaymentTerms",row("Suppliers",po["SupplierId"])["PaymentTermsId"])["NetDays"])
    ap = add("AccountsPayable", SupplierInvoiceId=inv["SupplierInvoiceId"], DueDate=due, OriginalAmount=total)
    if due < AS_OF and RNG.random()<.91:
        amount = total if RNG.random()<.9 else money(total*D(".5"))
        pay = add("SupplierPayments", PaymentReference=seq("SupplierPayments","SPAY"),
            SupplierId=po["SupplierId"], PaymentDate=min(AS_OF,due+timedelta(days=RNG.randint(0,10))),
            Amount=amount, CurrencyCode="CAD")
        add("SupplierPaymentApplications", SupplierPaymentId=pay["SupplierPaymentId"],
            PayableId=ap["PayableId"], AppliedAmount=amount)

def purchase(supplier,w,arrival,products,scenario=None):
    po_day = min(AS_OF, arrival-timedelta(days=RNG.randint(12,50)))
    if scenario == 1:
        po_day = AS_OF-timedelta(days=10)
    po = add("PurchaseOrders", PurchaseOrderNumber=seq("PurchaseOrders","PO"),
        SupplierId=supplier, BuyerId=RNG.randint(26,32), OrderDate=po_day,
        CurrencyCode="CAD", Status="Open")
    receipt = None
    received = []
    statuses = []
    for n,p in enumerate(products,1):
        qty=D(RNG.choice([2500,5000,7500,10000]))
        if scenario:
            qty=D(1000)
        received_qty = D(0)
        if arrival<=AS_OF:
            received_qty=qty if scenario or RNG.random()<.92 else qty/2
        status="Received" if received_qty==qty else "Partially Received" if received_qty else "Open"
        line=add("PurchaseOrderLines", PurchaseOrderId=po["PurchaseOrderId"], LineNumber=n,
            ProductId=p, WarehouseId=w, OrderedQuantity=qty, UnitCost=row("Products",p)["StandardCost"],
            RequestedArrivalDate=arrival-timedelta(days=2), ConfirmedArrivalDate=arrival if status=="Received" else max(arrival,AS_OF+timedelta(days=5)),
            Status=status)
        statuses.append(status)
        if received_qty:
            if receipt is None:
                receipt=add("PurchaseReceipts", ReceiptNumber=seq("PurchaseReceipts","GR"),
                    PurchaseOrderId=po["PurchaseOrderId"], WarehouseId=w, ReceiptDate=arrival,
                    SupplierPackingSlip=f"PS-{po['PurchaseOrderId']:06}")
            shelf=row("Products",p)["StandardShelfLifeDays"]
            manufacturing=arrival-timedelta(days=RNG.randint(5,45))
            expiry=manufacturing+timedelta(days=shelf)
            quality="Quarantine" if RNG.random()<.045 else "Released"
            coa=RNG.random()<.93
            if scenario:
                quality="Quarantine" if scenario==4 else "Released"
                if scenario==2:
                    expiry=AS_OF-timedelta(days=2)
                    manufacturing=expiry-timedelta(days=shelf)
                elif scenario==3:
                    expiry=AS_OF+timedelta(days=30)
                    manufacturing=expiry-timedelta(days=shelf)
                else:
                    manufacturing=arrival-timedelta(days=7)
                    expiry=manufacturing+timedelta(days=shelf)
                coa=True
            receive(po,line,receipt,received_qty,manufacturing,expiry,quality,coa)
            received.append((line,received_qty))
        else:
            PENDING[w,p] += qty
        if status=="Partially Received":
            PENDING[w,p] += qty-received_qty
    po["Status"] = "Received" if all(s=="Received" for s in statuses) else "Partially Received" if received else "Open"
    if received:
        supplier_invoice(po,received,arrival)
    return po

def purchasing():
    for _ in range(2992):
        supplier=RNG.randint(1,100)
        products=RNG.sample(SUPPLIER_PRODUCTS[supplier], RNG.randint(2,4))
        arrival=START+timedelta(days=RNG.randint(-90,790))
        purchase(supplier,RNG.randint(1,5),arrival,products)
    for i in range(1,9):
        p=742+i
        arrival=AS_OF+timedelta(days=10) if i==1 else AS_OF-timedelta(days=20)
        purchase(PRODUCT_SUPPLIER[p],1,arrival,[p],scenario=i)

def requirements(c,p):
    specific=REQUIREMENTS.get((c,p))
    days=specific["MinimumShelfLifeDays"] if specific else row("Customers",c)["MinimumShelfLifeDays"]
    return days, bool(specific and specific["RequiresCertificateOfAnalysis"])

def eligible(w,p,c,ship,delivery,qty):
    days, requires_coa = requirements(c,p)
    result=[]
    for lid in STOCK[w,p]:
        lot=row("InventoryLots",lid)
        if (RECEIPT_DATES[lid]<=ship and lot["QualityStatus"]=="Released"
                and (lot["ExpiryDate"]-delivery).days>=days
                and lot["ExpiryDate"]>=delivery
                and (not requires_coa or lid in COA)
                and BALANCES[w,lid]["QuantityOnHand"]-RESERVED[w,lid]>=qty):
            result.append(lid)
    return sorted(result,key=lambda lid:(row("InventoryLots",lid)["ExpiryDate"],lid))

def order(c,w,mode,requested,order_day,status):
    customer=row("Customers",c)
    return add("SalesOrders", SalesOrderNumber=seq("SalesOrders","SO"), CustomerId=c,
        ShipToAddressId=c, CustomerPurchaseOrder=f"DEMO-CPO-{len(DATA['SalesOrders'])+1:06}",
        AssignedCsrId=customer["AssignedCsrId"], OrderDate=order_day,
        RequestedDeliveryDate=requested, TransportModeId=mode, CurrencyCode="CAD",
        AllowPartialShipment=True, Status=status)

def sales_line(so,n,p,w,qty,requested,ship,days,status):
    return add("SalesOrderLines", SalesOrderId=so["SalesOrderId"], LineNumber=n,
        ProductId=p, WarehouseId=w, OrderedQuantity=D(qty),
        UnitPrice=row("Products",p)["StandardSellingPrice"],
        MinimumShelfLifeDays=requirements(so["CustomerId"],p)[0],
        RequestedDeliveryDate=requested, TransitBusinessDays=days, PlannedShipDate=ship, Status=status)

def reserve(line,lid,qty,day,consumed):
    w=line["WarehouseId"]; p=line["ProductId"]
    status="Consumed" if consumed else "Active"
    reservation=add("InventoryReservations", SalesOrderLineId=line["SalesOrderLineId"],
        ProductId=p, WarehouseId=w, LotId=lid, ReservedQuantity=D(qty),
        ReservationDate=dt(day,12), Status=status)
    if consumed:
        BALANCES[w,lid]["QuantityOnHand"]-=qty
    else:
        RESERVED[w,lid]+=qty
    return reservation

def history(so,day):
    add("OrderStatusHistory", SalesOrderId=so["SalesOrderId"], PreviousStatus=None,
        NewStatus=so["Status"], ChangedAt=dt(day,17), ChangedBy="Synthetic data generator",
        Reason="Initial simulated snapshot")

def sales_invoice(so,lines,day):
    inv=add("SalesInvoices", InvoiceNumber=seq("SalesInvoices","INV"),
        SalesOrderId=so["SalesOrderId"], InvoiceDate=day, CurrencyCode="CAD")
    total=D(0)
    for line in lines:
        qty=line["OrderedQuantity"]; price=line["UnitPrice"]
        tax=money(qty*price*D(".13"))
        total+=money(qty*price)+tax
        add("SalesInvoiceLines", SalesInvoiceId=inv["SalesInvoiceId"], SalesOrderId=so["SalesOrderId"],
            SalesOrderLineId=line["SalesOrderLineId"], Quantity=qty, UnitPrice=price, TaxAmount=tax)
    due=day+timedelta(days=row("PaymentTerms",row("Customers",so["CustomerId"])["PaymentTermsId"])["NetDays"])
    ar=add("AccountsReceivable", SalesInvoiceId=inv["SalesInvoiceId"], DueDate=due, OriginalAmount=total)
    if due<AS_OF and RNG.random()<.88:
        amt=total if RNG.random()<.9 else money(total*D(".5"))
        pay=add("CustomerPayments", PaymentReference=seq("CustomerPayments","CPAY"),
            CustomerId=so["CustomerId"], PaymentDate=min(AS_OF,due+timedelta(days=RNG.randint(0,20))),
            Amount=amt, CurrencyCode="CAD")
        add("CustomerPaymentApplications", CustomerPaymentId=pay["CustomerPaymentId"],
            ReceivableId=ar["ReceivableId"], AppliedAmount=amt)

def historical_sales():
    # Draw stock in chronological ship-date order; never ship future receipts.
    end=AS_OF-timedelta(days=15)
    products_by_warehouse={w:sorted(p for ww,p in STOCK if ww==w and p<=742) for w in range(1,6)}
    for idx in range(8000):
        ship=adjust(START+timedelta(days=(end-START).days*idx//7999),-1)
        c=RNG.randint(1,500); w=RNG.randint(1,5); mode=RNG.choice([1,1,2,3,4])
        province=row("CustomerAddresses",c)["ProvinceState"]
        days=ROUTES[w,mode,province]; delivery=shift(ship,days)
        want=RNG.randint(2,4)
        candidates=[]
        for _ in range(300):
            p=RNG.choice(products_by_warehouse[w])
            qty=D(RNG.choice([100,200,250,500,750,1000]))
            lots=eligible(w,p,c,ship,delivery,qty)
            if lots and p not in {a[0] for a in candidates}:
                candidates.append((p,qty,lots[0]))
                if len(candidates)==want:
                    break
        if not candidates:
            raise RuntimeError(f"No historical inventory on {ship} at warehouse {w}")
        so=order(c,w,mode,delivery,ship-timedelta(days=RNG.randint(3,14)),"Delivered")
        shipment=add("Shipments", ShipmentNumber=seq("Shipments","SH"),
            SalesOrderId=so["SalesOrderId"], WarehouseId=w, CarrierId=None if mode==4 else RNG.randint(1,10),
            TrackingNumber=None if mode==4 else f"DEMO-TRK-{so['SalesOrderId']:07}",
            PlannedShipDate=ship, ActualShipDate=ship, EstimatedDeliveryDate=delivery,
            ActualDeliveryDate=delivery, Status="Picked Up" if mode==4 else "Delivered")
        lines=[]
        for n,(p,qty,lid) in enumerate(candidates,1):
            line=sales_line(so,n,p,w,qty,delivery,ship,days,"Shipped")
            # Single allocation per historical line; each uses already received inventory.
            reservation=reserve(line,lid,qty,ship,True)
            lines.append(line)
            add("ShipmentLines", ShipmentId=shipment["ShipmentId"], SalesOrderId=so["SalesOrderId"],
                SalesOrderLineId=line["SalesOrderLineId"], ReservationId=reservation["ReservationId"],
                ShippedQuantity=qty)
            ledger(w,lid,p,ship,"Shipment",-qty,shipment["ShipmentNumber"])
        for day,event in [(ship,"Picked Up" if mode==4 else "Shipped"),(delivery,"Completed")]:
            add("ShipmentEvents", ShipmentId=shipment["ShipmentId"], EventDate=dt(day,16),
                EventType=event, EventDescription=f"Synthetic {event.lower()} event",
                ExternalEventKey=seq("ShipmentEvents","SHIP-EVT",8))
        if mode!=4:
            add("FreightCharges",ShipmentId=shipment["ShipmentId"],ChargeType="Base Freight",
                Amount=D(RNG.randint(100,1600)),CurrencyCode="CAD")
        sales_invoice(so,lines,ship)
        history(so,delivery)

def current_sales():
    for idx in range(2000):
        special=idx<9
        case=idx+1 if special else 0
        c=case if special else RNG.randint(9,500)
        w=1 if special else RNG.randint(1,5)
        mode=4 if case==8 else 1 if case in (6,9) else RNG.choice([1,1,2,3,4])
        province=row("CustomerAddresses",c)["ProvinceState"]
        days=ROUTES[w,mode,province]
        requested=shift(AS_OF, days if case==9 else -2 if case==8 else 5 if special else RNG.randint(-15,30))
        planned=shift(requested,-days)
        so=order(c,w,mode,requested,min(AS_OF,planned)-timedelta(days=RNG.randint(7,25)),"Open")
        statuses=[]
        for n in range(1,2 if special else RNG.randint(3,5)):
            p=748 if case==9 else 742+case if special else RNG.randint(1,742)
            qty=D(250 if case==9 else 500 if special else RNG.choice([250,500,750,1000,2000]))
            lots=eligible(w,p,c,max(AS_OF,planned),max(AS_OF,requested),qty)
            # Most open orders are intentionally unallocated. Case 5 is eligible
            # unallocated; case 6 is allocated for the future; 7 is credit hold.
            # Case 9 shares case 6 stock, but is due for release today.
            held=row("Customers",c)["CreditHold"]
            allocate=not held and bool(lots) and (case in (6,8,9) or (not special and RNG.random()<.45))
            status="Allocated" if allocate else "Open" if lots else "Backorder"
            if allocate and planned<=AS_OF:
                status="Ready to Ship"
            line=sales_line(so,n,p,w,qty,requested,planned,days,status)
            statuses.append(status)
            if allocate:
                reserve(line,lots[0],qty,AS_OF,False)
            elif status=="Backorder" and not held:
                # Reserve expected inbound quantity against a matching outstanding PO,
                # without creating a reservation against physical inventory.
                for pol, remaining in INBOUND[w,p]:
                    if remaining[0] <= 0:
                        continue
                    allocated=min(qty,remaining[0])
                    add("OrderSupplyAllocations", SalesOrderLineId=line["SalesOrderLineId"],
                        PurchaseOrderLineId=pol["PurchaseOrderLineId"], ProductId=p,
                        AllocatedQuantity=allocated, Status="Expected")
                    remaining[0]-=allocated
                    break
        so["Status"]="Credit Hold" if row("Customers",c)["CreditHold"] else (
            "Backorder" if "Backorder" in statuses else "Ready to Ship" if all(s=="Ready to Ship" for s in statuses)
            else "Allocated" if all(s in ("Allocated","Ready to Ship") for s in statuses) else "Open")
        history(so,AS_OF)

INBOUND=defaultdict(list)

def build():
    master_data()
    purchasing()
    received=defaultdict(Decimal)
    for r in DATA["PurchaseReceiptLines"]:
        received[r["PurchaseOrderLineId"]]+=r["ReceivedQuantity"]
    for pol in DATA["PurchaseOrderLines"]:
        remaining=pol["OrderedQuantity"]-received[pol["PurchaseOrderLineId"]]
        if remaining>0:
            INBOUND[pol["WarehouseId"],pol["ProductId"]].append((pol,[remaining]))
    for entries in INBOUND.values():
        entries.sort(key=lambda e:(e[0]["ConfirmedArrivalDate"],e[0]["PurchaseOrderLineId"]))
    historical_sales()
    current_sales()

def validate():
    assert len(DATA["Customers"])==500 and len(DATA["Products"])==750
    assert len(DATA["PurchaseOrders"])==3000 and len(DATA["SalesOrders"])==10000
    movement=defaultdict(Decimal)
    for t in DATA["InventoryTransactions"]:
        movement[t["WarehouseId"],t["LotId"]]+=t["QuantityChange"]
    for key,b in BALANCES.items():
        assert b["QuantityOnHand"]==movement[key]>=RESERVED[key]>=0, key
    demand=defaultdict(Decimal)
    for r in DATA["InventoryReservations"]:
        line=row("SalesOrderLines",r["SalesOrderLineId"])
        lot=row("InventoryLots",r["LotId"])
        assert line["ProductId"]==lot["ProductId"]==r["ProductId"]
        assert line["WarehouseId"]==r["WarehouseId"]
        assert RECEIPT_DATES[r["LotId"]] <= r["ReservationDate"].date()
        target=max(line["RequestedDeliveryDate"],r["ReservationDate"].date())
        assert (lot["ExpiryDate"]-target).days>=line["MinimumShelfLifeDays"]
        assert lot["QualityStatus"]=="Released"
        demand[r["SalesOrderLineId"]]+=r["ReservedQuantity"]
        assert demand[r["SalesOrderLineId"]]<=line["OrderedQuantity"]
    supply=defaultdict(Decimal); received=defaultdict(Decimal)
    for r in DATA["PurchaseReceiptLines"]:
        p=row("PurchaseOrderLines",r["PurchaseOrderLineId"])
        h=row("PurchaseReceipts",r["ReceiptId"])
        assert p["PurchaseOrderId"]==h["PurchaseOrderId"] and p["WarehouseId"]==h["WarehouseId"]
        received[p["PurchaseOrderLineId"]]+=r["ReceivedQuantity"]
        assert received[p["PurchaseOrderLineId"]]<=p["OrderedQuantity"]
    for a in DATA["OrderSupplyAllocations"]:
        pid=a["PurchaseOrderLineId"]; supply[pid]+=a["AllocatedQuantity"]
        assert supply[pid]+received[pid]<=row("PurchaseOrderLines",pid)["OrderedQuantity"]
    for invoice,lines,accounts,ikey,price in [
        ("SalesInvoices","SalesInvoiceLines","AccountsReceivable","SalesInvoiceId","UnitPrice"),
        ("SupplierInvoices","SupplierInvoiceLines","AccountsPayable","SupplierInvoiceId","UnitCost")]:
        totals=defaultdict(Decimal)
        for l in DATA[lines]:
            totals[l[ikey]]+=money(l["Quantity"]*l[price])+l["TaxAmount"]
        for a in DATA[accounts]:
            assert a["OriginalAmount"]==totals[a[ikey]]
    # Dedicated positive-control scenarios: eligible unallocated, allocated
    # for a future shipment, and deliberately ready for release today.
    for oid,status in [(8005,"Open"),(8006,"Allocated"),(8009,"Ready to Ship")]:
        assert row("SalesOrders",oid)["Status"]==status, oid
        line=next(l for l in DATA["SalesOrderLines"] if l["SalesOrderId"]==oid)
        reservations=[r for r in DATA["InventoryReservations"]
                      if r["SalesOrderLineId"]==line["SalesOrderLineId"] and r["Status"]=="Active"]
        assert line["Status"]==status, oid
        if oid==8005:
            assert not reservations
            assert eligible(line["WarehouseId"],line["ProductId"],row("SalesOrders",oid)["CustomerId"],
                            AS_OF,line["RequestedDeliveryDate"],line["OrderedQuantity"])
        else:
            assert sum(r["ReservedQuantity"] for r in reservations)==line["OrderedQuantity"]
            assert (line["PlannedShipDate"]>AS_OF if oid==8006 else line["PlannedShipDate"]==AS_OF)
    print("PASS: Python snapshot validation, including dedicated shipment release scenarios.")

def load(connection_string):
    import pyodbc
    with pyodbc.connect(connection_string,autocommit=False) as conn:
        cur=conn.cursor()
        cur.execute("""SET NOCOUNT ON; SET XACT_ABORT ON; SET QUOTED_IDENTIFIER ON; SET ANSI_NULLS ON;
        SET ANSI_PADDING ON; SET ANSI_WARNINGS ON; SET ARITHABORT ON;
        SET CONCAT_NULL_YIELDS_NULL ON; SET NUMERIC_ROUNDABORT OFF;""")
        if cur.execute("SELECT DB_NAME()").fetchone()[0]!="HfiDistributionLab":
            raise RuntimeError("Incorrect target database.")
        rc=cur.execute("""IF @@TRANCOUNT=0 BEGIN TRANSACTION;
        DECLARE @result INT;
        EXEC @result = sys.sp_getapplock @Resource=N'HfiDistributionLabSeed',
          @LockMode='Exclusive', @LockOwner='Transaction', @LockTimeout=10000;
        SELECT @result;""").fetchone()[0]
        if rc<0:
            raise RuntimeError("Could not obtain seed lock.")
        counts={t:cur.execute(f"SELECT COUNT_BIG(*) FROM dbo.[{t}]").fetchone()[0] for t in TABLES}
        if any(counts.values()):
            conn.rollback()
            if all(counts[t]==len(DATA[t]) for t in TABLES):
                print("Matching table counts already exist. No rows inserted.")
                print("Run SQL validation to verify the existing snapshot.")
                return
            raise RuntimeError("Database is not empty; refusing to overwrite or append. No changes made.")
        try:
            for t in TABLES:
                rows=DATA[t]
                if not rows:
                    continue
                cols=list(rows[0])
                sql=f"INSERT INTO dbo.[{t}] ({','.join('['+c+']' for c in cols)}) VALUES ({','.join('?' for _ in cols)})"
                if t in IDS:
                    cur.execute(f"SET IDENTITY_INSERT dbo.[{t}] ON;")
                # ODBC Driver 18 supports parameter-array batches.
                cur.fast_executemany = True
                for start in range(0,len(rows),2000):
                    cur.executemany(sql,[tuple(r[c] for c in cols) for r in rows[start:start+2000]])
                if t in IDS:
                    cur.execute(f"SET IDENTITY_INSERT dbo.[{t}] OFF;")
                print(f"Inserted {t}: {len(rows):,}",flush=True)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    print("PASS: SQL transaction committed.")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run",action="store_true")
    parser.add_argument("--connection-string",default=os.environ.get("HFI_DISTRIBUTION_CONNECTION_STRING",
        "DRIVER={ODBC Driver 18 for SQL Server};SERVER=localhost;DATABASE=HfiDistributionLab;Trusted_Connection=yes;TrustServerCertificate=yes;"))
    args=parser.parse_args()
    build()
    validate()
    print(f"Simulation date: {AS_OF}")
    for t in TABLES:
        print(f"{t:30} {len(DATA[t]):>8,}")
    print(f"{'Total rows':30} {sum(map(len,DATA.values())):>8,}")
    if not args.dry_run:
        load(args.connection_string)

if __name__=="__main__":
    main()
