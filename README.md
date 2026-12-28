# HFI Distribution Lab

**Enterprise chemical distribution ERP simulation and operational automation**

A portfolio project by **Here For IT Solutions Inc.** demonstrating a shared SQL Server data platform, customer-facing applications, customer service automation, inventory fulfilment decision support and ERP–warehouse integration.

All companies, people, transactions and inventory are synthetic. This is an independently built demonstration inspired by general distribution workflows, not a copy of a proprietary ERP or a former client's data.

**Portfolio:** [hereforit.ca](https://hereforit.ca) · **Companion project:** [HFI Commercial Banking Automation Lab](https://github.com/mitchgav/hfi-banking-lab)

## Applications

| Application | Demonstrated capabilities | Local address |
|---|---|---|
| Customer Order Tracking | Order-specific signed links, live order details, line quantities and shipment events | http://127.0.0.1:5050 |
| Customer Service Automation | Order confirmations, PDF generation, email drafts, supplier ETA requests and missed pickup notifications | http://127.0.0.1:5051 |
| Intelligent Backorder Management | Lot eligibility, FEFO allocation proposals, business-calendar scheduling, exception persistence and CSV reporting | http://127.0.0.1:5052 |
| ERP–WMS Integration | Durable JSON outbound requests, duplicate protection, simulated acknowledgements and inventory reconciliation | http://127.0.0.1:5053 |

## System architecture

```mermaid
flowchart LR
    subgraph Core["Shared ERP platform"]
        G["Deterministic Python generator"] --> DB[("SQL Server ERP")]
        DB --> V["Reusable SQL views"]
    end
    V --> T["Customer tracking portal"]
    V --> C["CSR workstation"]
    V --> B["Backorder decision support"]
    C -. "Signed tracking links" .-> T
    B --> E["Persistent exceptions"]
    E --> DB
    V --> W["WMS integration"]
    B -. "Shared fulfilment rules" .-> W
    W --> O["Outbound JSON outbox"]
    O --> S["Simulated warehouse"]
    S --> A["Acknowledgements and stock snapshot"]
    A --> R["Reconciliation dashboard"]
    O --> DB
    A --> DB
```

### Technology stack

- Python 3.12, Flask, Jinja2 and pyodbc.
- SQL Server, relational constraints, indexes, views and transactional persistence.
- ReportLab for order confirmation PDFs.
- Python email generation and Outlook-compatible EML drafts.
- ItsDangerous signed links with a seven-day validity period.
- JSON message transformation and a simulated warehouse integration.
- Git and GitHub for source control.

## Synthetic enterprise dataset

The generator uses a fixed random seed and a simulation date of **December 28, 2026**. The initial validated snapshot contains **290,774 records** across related master-data, purchasing, inventory, sales, shipping and accounting tables.

| Entity | Initial records |
|---|---:|
| Customers | 500 |
| Suppliers | 100 |
| Products | 750 |
| Warehouses | 5 |
| Warehouse locations | 100 |
| Purchase orders | 3,000 |
| Purchase order lines | 8,935 |
| Inventory lots | 8,349 |
| Inventory transactions | 32,381 |
| Sales orders | 10,000 |
| Sales order lines | 30,003 |
| Inventory reservations | 25,734 |
| Shipments | 8,000 |
| Shipment events | 16,000 |
| Sales invoices | 8,000 |
| Supplier invoices | 2,800 |

The starting sales order portfolio includes 8,000 delivered orders and 2,000 active orders: 1,423 backorders, 437 open orders, 48 credit holds, 46 ready-to-ship orders and 46 allocated orders.

### Data design

Purchase order receipts associate supplier lots with products, warehouses (bin-level inventory is not modelled), manufacturing dates, expiry dates and receipt dates. Availability is calculated from physical on-hand quantities minus active reservations. Expected inbound supply allocations are separate from physical lot reservations.

Accounting tables model invoices, receivables, payables, payments and payment applications. The included validation script independently checks inventory ledger reconciliation, reservation eligibility, invoice totals, payment applications, shipment quantities and receipt provenance.

## Application 1 — Customer Order Tracking

A customer-facing, read-only portal that retrieves ERP order information via a signed order-specific link. The root page does not expose an order directory.

- Customer PO reference and order status.
- Item-level ordered, shipped and outstanding quantities.
- Requested delivery or pickup date and transport mode.
- Shipment details, carrier reference and event history.
- Parameterized SQL queries and expiring tracking links.

![Customer order tracking](docs/screenshots/01-order-tracking.png)

## Application 2 — Customer Service Automation

An internal CSR workstation that consolidates live ERP information into reusable communication workflows.

- Generate order confirmation PDFs with quantities and pricing.
- Prepare order status, backorder and missed-pickup email drafts.
- Identify associated inbound purchase orders and prepare supplier ETA requests.
- Download Outlook-compatible EML files.
- Include a signed tracking link when the portal signing secret is shared.

All communications are generated as drafts. The application does not transmit email.

![Customer service workstation](docs/screenshots/02-customer-service.png)

![Generated order confirmation](docs/screenshots/03-order-confirmation.png)

## Application 3 — Intelligent Backorder Management

A decision-support engine that evaluates active order lines and proposes eligible inventory allocations using FEFO (First Expired, First Out).

```mermaid
flowchart TD
    A["Outstanding sales order line"] --> H{"Credit or quality hold?"}
    H -->|Yes| X["Record exception"]
    H -->|No| B["Check current lot reservations"]
    B --> C{"Fully reserved and eligible?"}
    C -->|Yes| D{"Planned ship date reached?"}
    D -->|Yes| E["Ready for release or pickup follow-up"]
    D -->|No| F["Wait for ship date"]
    C -->|No| G["Evaluate available stock, shelf life and quality"]
    G --> I{"Eligible quantity available?"}
    I -->|Yes| J["Propose FEFO allocation"]
    I -->|No| K["Review inbound supply and exceptions"]
```

Business rules account for customer-specific minimum remaining shelf life at projected arrival, quality release, COA availability, single-lot requirements, transit business days and competing inventory demand.

A shared virtual stock balance prevents competing allocation proposals from double-counting inventory. The scan persists detected exceptions and resolves previously open exceptions that no longer apply. Repeated scans avoid duplicate open exceptions.

The engine proposes allocations; this MVP does **not** write stock reservations or change ERP order statuses.

![Backorder decision support](docs/screenshots/04-backorder-management.png)

### Dedicated business scenarios

| Order | Purpose |
|---|---|
| SO-008001 | Inbound purchase order expected after planned shipment |
| SO-008002 | Expired inventory |
| SO-008003 | Insufficient remaining shelf life |
| SO-008004 | Inventory under quarantine |
| SO-008005 | Eligible inventory awaiting allocation |
| SO-008006 | Allocated stock with future ship date |
| SO-008007 | Customer credit hold |
| SO-008008 | Missed customer pickup |
| SO-008009 | Fully reserved, shelf-life-compliant order ready for shipment |

## Application 4 — ERP–WMS Integration and Reconciliation

The integration combines shared Python fulfilment rules with the SQL shipment release queue, transforms active reservations into structured JSON warehouse requests, and records them in a durable outbound table.

Each reservation has a unique outbound event key and each request can receive one simulated acknowledgement. Rerunning the publisher skips existing requests. The simulator intentionally produces successful acknowledgements, missing acknowledgements, wrong lot identifiers, quantity mismatches and rejections. A simulated WMS inventory snapshot is compared against ERP on-hand inventory.

![Warehouse acknowledgement reconciliation](docs/screenshots/05-wms-integration.png)

![Inventory reconciliation](docs/screenshots/06-inventory-reconciliation.png)

The MVP is a local integration simulation, not a connection to an external WMS. It does not post shipment confirmations or modify physical stock.

## Repository structure

```text
hfi-distribution-lab/
├── database/
│   ├── 001_create_database.sql
│   ├── 002_create_schema.sql
│   ├── 003_validate_data.sql
│   ├── 004_create_views.sql
│   └── 005_create_wms_integration.sql
├── scripts/
│   └── generate_data.py
├── src/
│   ├── order-tracking/app.py
│   ├── customer-service/app.py
│   ├── backorder-management/app.py
│   └── wms-integration/app.py
├── docs/screenshots/
├── requirements.txt
└── README.md
```

## Run locally (Windows PowerShell)

### Prerequisites

- Python 3.12 or compatible version.
- SQL Server accessible as `localhost` with Windows authentication.
- Microsoft ODBC Driver 18 for SQL Server.
- `sqlcmd`.
- A user with permission to create the lab database and execute the schema.

Clone the repository and open its root directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

On a **new, empty lab database**, create the database and schema, generate the data, validate and create the views and WMS staging tables:

```powershell
sqlcmd -S localhost -E -C -b -i database/001_create_database.sql
sqlcmd -S localhost -d HfiDistributionLab -E -C -b -i database/002_create_schema.sql
.\.venv\Scripts\python.exe scripts/generate_data.py
sqlcmd -S localhost -d HfiDistributionLab -E -C -b -i database/003_validate_data.sql
sqlcmd -S localhost -d HfiDistributionLab -E -C -b -i database/004_create_views.sql
sqlcmd -S localhost -d HfiDistributionLab -E -C -b -i database/005_create_wms_integration.sql
```

Schema creation is a one-time migration. Do not rerun it against an initialized database. The data generator refuses to overwrite or append to a nonempty dataset; after application state has been recorded, do not rerun it to reset the demonstration. Views and WMS integration table creation can be rerun.

The default connection is local Windows authentication using the ODBC driver. To use another SQL Server connection, set the connection string in environment variables rather than source control. The generator uses `HFI_DISTRIBUTION_CONNECTION_STRING`; the Flask applications use `HFI_ERP_CONNECTION`.

### Customer tracking and CSR applications

Generate a temporary signing secret in PowerShell:

```powershell
$env:HFI_PORTAL_SECRET = (.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))")
.\.venv\Scripts\python.exe src/order-tracking/app.py --link SO-008009
.\.venv\Scripts\python.exe src/order-tracking/app.py --link SO-000001
.\.venv\Scripts\python.exe src/order-tracking/app.py
```

Open the generated URLs, not just the application root. Launch the following applications in separate PowerShell windows. To enable CSR tracking links, the CSR process must inherit the same signing secret as the tracking process. Never commit the secret.

```powershell
.\.venv\Scripts\python.exe src/customer-service/app.py
.\.venv\Scripts\python.exe src/backorder-management/app.py
.\.venv\Scripts\python.exe src/wms-integration/app.py
```

Each command runs its own local web server on the corresponding port listed above.

## Testing and validation

```powershell
.\.venv\Scripts\python.exe scripts/generate_data.py --dry-run
sqlcmd -S localhost -d HfiDistributionLab -E -C -b -i database/003_validate_data.sql
.\.venv\Scripts\python.exe src/backorder-management/app.py --self-test
.\.venv\Scripts\python.exe src/wms-integration/app.py --self-test
```

The initial database load committed successfully and the independent SQL validation returned PASS. The shared SQL views passed dedicated release checks for both the future shipment scenario and same-day shipment scenario. The rule scripts include executable self-tests covering allocation competition, shelf life, credit holds, single-lot requirements and reconciliation states.

For manual integration testing:

1. Open the signed link for a delivered order and for SO-008009.
2. Generate a customer order confirmation and a backorder communication from the CSR workstation.
3. Run the backorder exception scan twice; if the underlying state is unchanged, the second run should create no new open exceptions.
4. Generate WMS outbound requests twice; the repeat run should skip requests with the same reservation IDs.
5. Simulate WMS acknowledgements and compare stock balances. Inspect the matched SO-008009 and the intentionally introduced exceptions.

## Scope and limitations

- All data and the warehouse interface are simulated.
- Applications are local demonstration servers, not hardened production deployments.
- The business calendar and illustrative taxes are simplified; the dataset does not model every jurisdiction or operational edge case.
- The backorder engine proposes allocations but does not commit reservations or update sales-order statuses.
- The WMS outbox models one request per reservation and one acknowledgement per request; retries, partial confirmation workflows, message versioning and real carrier/WMS transport are future work.
- The CSR suite generates drafts and documents, not real emails.
- Signed links are bearer links, not a substitute for full production authentication and authorization.
- Database access uses local credentials. Production deployment requires least-privilege access, TLS certificate validation, managed secrets, broader automated testing and operational monitoring.

## About

Developed as part of the HFI technical portfolio, demonstrating transferable skills in SQL data modelling, operational workflow automation, enterprise integration and business-rule evaluation.

Copyright © 2026 Here For IT Solutions Inc. All rights reserved. Third-party components remain subject to their respective licenses.
