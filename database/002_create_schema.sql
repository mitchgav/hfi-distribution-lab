SET NOCOUNT ON;
SET XACT_ABORT ON;
SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
SET ANSI_PADDING ON;
SET ANSI_WARNINGS ON;
SET ARITHABORT ON;
SET CONCAT_NULL_YIELDS_NULL ON;
SET NUMERIC_ROUNDABORT OFF;

IF DB_NAME() <> 'HfiDistributionLab'
    THROW 50001, 'Incorrect database selected.', 1;

BEGIN TRY

    BEGIN TRANSACTION;

    -- =============================================
    -- MASTER DATA
    -- =============================================

    CREATE TABLE dbo.UnitsOfMeasure (
        UnitCode VARCHAR(10) PRIMARY KEY,
        Description NVARCHAR(100) NOT NULL
    );

    CREATE TABLE dbo.PaymentTerms (
        PaymentTermsId INT IDENTITY PRIMARY KEY,
        TermsCode VARCHAR(20) NOT NULL UNIQUE,
        Description NVARCHAR(100) NOT NULL,
        NetDays INT NOT NULL CHECK (NetDays >= 0)
    );

    CREATE TABLE dbo.Employees (
        EmployeeId INT IDENTITY PRIMARY KEY,
        EmployeeNumber VARCHAR(20) NOT NULL UNIQUE,
        FirstName NVARCHAR(100) NOT NULL,
        LastName NVARCHAR(100) NOT NULL,
        Department NVARCHAR(100) NOT NULL,
        Email NVARCHAR(200),
        IsActive BIT NOT NULL DEFAULT 1
    );

    CREATE TABLE dbo.Customers (
        CustomerId INT IDENTITY PRIMARY KEY,
        CustomerNumber VARCHAR(20) NOT NULL UNIQUE,
        CompanyName NVARCHAR(200) NOT NULL,
        Industry NVARCHAR(100),
        PaymentTermsId INT NOT NULL
            REFERENCES dbo.PaymentTerms(PaymentTermsId),
        AssignedCsrId INT
            REFERENCES dbo.Employees(EmployeeId),
        SalesRepresentativeId INT
            REFERENCES dbo.Employees(EmployeeId),
        CreditLimit DECIMAL(19,2) NOT NULL
            CHECK (CreditLimit >= 0),
        CurrencyCode CHAR(3) NOT NULL DEFAULT 'CAD',
        MinimumShelfLifeDays INT NOT NULL DEFAULT 0
            CHECK (MinimumShelfLifeDays >= 0),
        CreditHold BIT NOT NULL DEFAULT 0,
        IsActive BIT NOT NULL DEFAULT 1
    );

    CREATE TABLE dbo.CustomerAddresses (
        AddressId INT IDENTITY PRIMARY KEY,
        CustomerId INT NOT NULL
            REFERENCES dbo.Customers(CustomerId),
        AddressType VARCHAR(20) NOT NULL
            CHECK (AddressType IN ('Billing', 'Shipping', 'Both')),
        AddressLine1 NVARCHAR(200) NOT NULL,
        AddressLine2 NVARCHAR(200),
        City NVARCHAR(100) NOT NULL,
        ProvinceState NVARCHAR(50) NOT NULL,
        PostalCode VARCHAR(20) NOT NULL,
        CountryCode CHAR(2) NOT NULL,
        UNIQUE (AddressId, CustomerId)
    );

    CREATE TABLE dbo.CustomerContacts (
        ContactId INT IDENTITY PRIMARY KEY,
        CustomerId INT NOT NULL
            REFERENCES dbo.Customers(CustomerId),
        ContactName NVARCHAR(200) NOT NULL,
        Email NVARCHAR(200),
        Phone VARCHAR(40),
        ContactRole NVARCHAR(100)
    );

    CREATE TABLE dbo.Suppliers (
        SupplierId INT IDENTITY PRIMARY KEY,
        SupplierNumber VARCHAR(20) NOT NULL UNIQUE,
        CompanyName NVARCHAR(200) NOT NULL,
        PaymentTermsId INT NOT NULL
            REFERENCES dbo.PaymentTerms(PaymentTermsId),
        CurrencyCode CHAR(3) NOT NULL DEFAULT 'CAD',
        CountryCode CHAR(2) NOT NULL,
        IsActive BIT NOT NULL DEFAULT 1
    );

    CREATE TABLE dbo.Products (
        ProductId INT IDENTITY PRIMARY KEY,
        ProductCode VARCHAR(30) NOT NULL UNIQUE,
        ProductName NVARCHAR(200) NOT NULL,
        ProductCategory NVARCHAR(100) NOT NULL,
        BaseUnitCode VARCHAR(10) NOT NULL
            REFERENCES dbo.UnitsOfMeasure(UnitCode),
        StandardShelfLifeDays INT NOT NULL
            CHECK (StandardShelfLifeDays > 0),
        StandardCost DECIMAL(19,4) NOT NULL
            CHECK (StandardCost >= 0),
        StandardSellingPrice DECIMAL(19,4) NOT NULL
            CHECK (StandardSellingPrice >= 0),
        IsLotControlled BIT NOT NULL DEFAULT 1,
        IsHazardous BIT NOT NULL DEFAULT 0,
        IsActive BIT NOT NULL DEFAULT 1
    );

    CREATE TABLE dbo.ProductSuppliers (
        ProductId INT NOT NULL
            REFERENCES dbo.Products(ProductId),
        SupplierId INT NOT NULL
            REFERENCES dbo.Suppliers(SupplierId),
        SupplierProductCode VARCHAR(50),
        LeadTimeDays INT NOT NULL
            CHECK (LeadTimeDays >= 0),
        IsPreferred BIT NOT NULL DEFAULT 0,
        PRIMARY KEY (ProductId, SupplierId)
    );

    CREATE TABLE dbo.ProductPackaging (
        PackagingId INT IDENTITY PRIMARY KEY,
        ProductId INT NOT NULL
            REFERENCES dbo.Products(ProductId),
        PackagingType NVARCHAR(50) NOT NULL,
        QuantityPerPackage DECIMAL(18,3) NOT NULL
            CHECK (QuantityPerPackage > 0),
        UNIQUE (ProductId, PackagingType, QuantityPerPackage)
    );

    CREATE TABLE dbo.CustomerProductRequirements (
        CustomerId INT NOT NULL
            REFERENCES dbo.Customers(CustomerId),
        ProductId INT NOT NULL
            REFERENCES dbo.Products(ProductId),
        MinimumShelfLifeDays INT NOT NULL
            CHECK (MinimumShelfLifeDays >= 0),
        RequiresCertificateOfAnalysis BIT NOT NULL DEFAULT 0,
        RequiresSingleLot BIT NOT NULL DEFAULT 0,
        PRIMARY KEY (CustomerId, ProductId)
    );

    CREATE TABLE dbo.Warehouses (
        WarehouseId INT IDENTITY PRIMARY KEY,
        WarehouseCode VARCHAR(20) NOT NULL UNIQUE,
        WarehouseName NVARCHAR(200) NOT NULL,
        City NVARCHAR(100) NOT NULL,
        ProvinceState NVARCHAR(50) NOT NULL,
        CountryCode CHAR(2) NOT NULL,
        IsActive BIT NOT NULL DEFAULT 1
    );

    CREATE TABLE dbo.WarehouseLocations (
        LocationId INT IDENTITY PRIMARY KEY,
        WarehouseId INT NOT NULL
            REFERENCES dbo.Warehouses(WarehouseId),
        LocationCode VARCHAR(30) NOT NULL,
        LocationType VARCHAR(30) NOT NULL,
        UNIQUE (WarehouseId, LocationCode)
    );

    -- =============================================
    -- TRANSPORTATION AND SCHEDULING
    -- =============================================

    CREATE TABLE dbo.TransportModes (
        TransportModeId INT IDENTITY PRIMARY KEY,
        ModeCode VARCHAR(20) NOT NULL UNIQUE,
        Description NVARCHAR(100) NOT NULL,
        IsCustomerPickup BIT NOT NULL DEFAULT 0
    );

    CREATE TABLE dbo.Carriers (
        CarrierId INT IDENTITY PRIMARY KEY,
        CarrierCode VARCHAR(20) NOT NULL UNIQUE,
        CarrierName NVARCHAR(200) NOT NULL,
        IsActive BIT NOT NULL DEFAULT 1
    );

    CREATE TABLE dbo.TransitTimeRules (
        TransitRuleId INT IDENTITY PRIMARY KEY,
        WarehouseId INT NOT NULL
            REFERENCES dbo.Warehouses(WarehouseId),
        TransportModeId INT NOT NULL
            REFERENCES dbo.TransportModes(TransportModeId),
        DestinationProvinceState NVARCHAR(50) NOT NULL,
        DestinationCountryCode CHAR(2) NOT NULL,
        TransitBusinessDays INT NOT NULL
            CHECK (TransitBusinessDays >= 0),
        UNIQUE (
            WarehouseId,
            TransportModeId,
            DestinationProvinceState,
            DestinationCountryCode
        )
    );

    CREATE TABLE dbo.BusinessCalendar (
        CalendarDate DATE PRIMARY KEY,
        IsBusinessDay BIT NOT NULL,
        HolidayName NVARCHAR(100)
    );

    -- =============================================
    -- PURCHASING
    -- =============================================

    CREATE TABLE dbo.PurchaseOrders (
        PurchaseOrderId INT IDENTITY PRIMARY KEY,
        PurchaseOrderNumber VARCHAR(30) NOT NULL UNIQUE,
        SupplierId INT NOT NULL
            REFERENCES dbo.Suppliers(SupplierId),
        BuyerId INT
            REFERENCES dbo.Employees(EmployeeId),
        OrderDate DATE NOT NULL,
        CurrencyCode CHAR(3) NOT NULL,
        Status VARCHAR(30) NOT NULL
            CHECK (Status IN (
                'Open', 'Partially Received',
                'Received', 'Cancelled', 'Closed'
            ))
    );

    CREATE TABLE dbo.PurchaseOrderLines (
        PurchaseOrderLineId INT IDENTITY PRIMARY KEY,
        PurchaseOrderId INT NOT NULL
            REFERENCES dbo.PurchaseOrders(PurchaseOrderId),
        LineNumber INT NOT NULL CHECK (LineNumber > 0),
        ProductId INT NOT NULL
            REFERENCES dbo.Products(ProductId),
        WarehouseId INT NOT NULL
            REFERENCES dbo.Warehouses(WarehouseId),
        OrderedQuantity DECIMAL(18,3) NOT NULL
            CHECK (OrderedQuantity > 0),
        UnitCost DECIMAL(19,4) NOT NULL
            CHECK (UnitCost >= 0),
        RequestedArrivalDate DATE NOT NULL,
        ConfirmedArrivalDate DATE,
        Status VARCHAR(30) NOT NULL
            CHECK (Status IN (
                'Open', 'Partially Received',
                'Received', 'Cancelled', 'Closed'
            )),
        UNIQUE (PurchaseOrderId, LineNumber),
        UNIQUE (PurchaseOrderLineId, ProductId)
    );

    -- =============================================
    -- INVENTORY LOTS AND RECEIVING
    -- =============================================

    CREATE TABLE dbo.InventoryLots (
        LotId INT IDENTITY PRIMARY KEY,
        ProductId INT NOT NULL,
        SupplierId INT NOT NULL,
        LotNumber VARCHAR(50) NOT NULL,
        ManufacturingDate DATE NOT NULL,
        ExpiryDate DATE NOT NULL,
        QualityStatus VARCHAR(20) NOT NULL
            CHECK (QualityStatus IN (
                'Released', 'Quarantine', 'Rejected'
            )),
        CHECK (ExpiryDate > ManufacturingDate),
        FOREIGN KEY (ProductId, SupplierId)
            REFERENCES dbo.ProductSuppliers(ProductId, SupplierId),
        UNIQUE (ProductId, SupplierId, LotNumber),
        UNIQUE (LotId, ProductId)
    );

    CREATE TABLE dbo.PurchaseReceipts (
        ReceiptId INT IDENTITY PRIMARY KEY,
        ReceiptNumber VARCHAR(30) NOT NULL UNIQUE,
        PurchaseOrderId INT NOT NULL
            REFERENCES dbo.PurchaseOrders(PurchaseOrderId),
        WarehouseId INT NOT NULL
            REFERENCES dbo.Warehouses(WarehouseId),
        ReceiptDate DATE NOT NULL,
        SupplierPackingSlip VARCHAR(50)
    );

    CREATE TABLE dbo.PurchaseReceiptLines (
        ReceiptLineId INT IDENTITY PRIMARY KEY,
        ReceiptId INT NOT NULL
            REFERENCES dbo.PurchaseReceipts(ReceiptId),
        PurchaseOrderLineId INT NOT NULL,
        ProductId INT NOT NULL,
        LotId INT NOT NULL,
        ReceivedQuantity DECIMAL(18,3) NOT NULL
            CHECK (ReceivedQuantity > 0),
        FOREIGN KEY (PurchaseOrderLineId, ProductId)
            REFERENCES dbo.PurchaseOrderLines(
                PurchaseOrderLineId, ProductId
            ),
        FOREIGN KEY (LotId, ProductId)
            REFERENCES dbo.InventoryLots(LotId, ProductId)
    );

    CREATE TABLE dbo.LotQualityDocuments (
        DocumentId INT IDENTITY PRIMARY KEY,
        LotId INT NOT NULL
            REFERENCES dbo.InventoryLots(LotId),
        DocumentType VARCHAR(30) NOT NULL,
        DocumentReference NVARCHAR(200) NOT NULL,
        ReceivedDate DATE NOT NULL
    );

    CREATE TABLE dbo.InventoryBalances (
        WarehouseId INT NOT NULL
            REFERENCES dbo.Warehouses(WarehouseId),
        LotId INT NOT NULL,
        ProductId INT NOT NULL,
        QuantityOnHand DECIMAL(18,3) NOT NULL
            CHECK (QuantityOnHand >= 0),
        FOREIGN KEY (LotId, ProductId)
            REFERENCES dbo.InventoryLots(LotId, ProductId),
        PRIMARY KEY (WarehouseId, LotId),
        UNIQUE (WarehouseId, LotId, ProductId)
    );

    CREATE TABLE dbo.InventoryTransactions (
        InventoryTransactionId BIGINT IDENTITY PRIMARY KEY,
        WarehouseId INT NOT NULL,
        LotId INT NOT NULL,
        ProductId INT NOT NULL,
        TransactionDate DATETIME2 NOT NULL,
        TransactionType VARCHAR(30) NOT NULL
            CHECK (TransactionType IN (
                'Receipt', 'Shipment', 'TransferIn',
                'TransferOut', 'Adjustment', 'Return'
            )),
        QuantityChange DECIMAL(18,3) NOT NULL
            CHECK (QuantityChange <> 0),
        ReferenceNumber VARCHAR(50),
        ExternalEventKey VARCHAR(100) NOT NULL UNIQUE,
        FOREIGN KEY (WarehouseId, LotId, ProductId)
            REFERENCES dbo.InventoryBalances(
                WarehouseId, LotId, ProductId
            )
    );

    -- =============================================
    -- SALES ORDERS
    -- =============================================

    CREATE TABLE dbo.SalesOrders (
        SalesOrderId INT IDENTITY PRIMARY KEY,
        SalesOrderNumber VARCHAR(30) NOT NULL UNIQUE,
        CustomerId INT NOT NULL,
        ShipToAddressId INT NOT NULL,
        CustomerPurchaseOrder VARCHAR(50),
        AssignedCsrId INT
            REFERENCES dbo.Employees(EmployeeId),
        OrderDate DATE NOT NULL,
        RequestedDeliveryDate DATE NOT NULL,
        TransportModeId INT NOT NULL
            REFERENCES dbo.TransportModes(TransportModeId),
        CurrencyCode CHAR(3) NOT NULL,
        AllowPartialShipment BIT NOT NULL DEFAULT 1,
        Status VARCHAR(30) NOT NULL
            CHECK (Status IN (
                'Open', 'Backorder', 'Allocated',
                'Credit Hold', 'Quality Hold',
                'Ready to Ship', 'Partially Shipped',
                'Shipped', 'Delivered', 'Cancelled', 'Closed'
            )),
        FOREIGN KEY (CustomerId)
            REFERENCES dbo.Customers(CustomerId),
        FOREIGN KEY (ShipToAddressId, CustomerId)
            REFERENCES dbo.CustomerAddresses(AddressId, CustomerId)
    );

    CREATE TABLE dbo.SalesOrderLines (
        SalesOrderLineId INT IDENTITY PRIMARY KEY,
        SalesOrderId INT NOT NULL
            REFERENCES dbo.SalesOrders(SalesOrderId),
        LineNumber INT NOT NULL CHECK (LineNumber > 0),
        ProductId INT NOT NULL
            REFERENCES dbo.Products(ProductId),
        WarehouseId INT NOT NULL
            REFERENCES dbo.Warehouses(WarehouseId),
        OrderedQuantity DECIMAL(18,3) NOT NULL
            CHECK (OrderedQuantity > 0),
        UnitPrice DECIMAL(19,4) NOT NULL
            CHECK (UnitPrice >= 0),
        MinimumShelfLifeDays INT NOT NULL
            CHECK (MinimumShelfLifeDays >= 0),
        RequestedDeliveryDate DATE NOT NULL,
        TransitBusinessDays INT NOT NULL
            CHECK (TransitBusinessDays >= 0),
        PlannedShipDate DATE,
        Status VARCHAR(30) NOT NULL
            CHECK (Status IN (
                'Open', 'Backorder', 'Allocated',
                'Quality Hold', 'Ready to Ship',
                'Partially Shipped', 'Shipped',
                'Cancelled', 'Closed'
            )),
        UNIQUE (SalesOrderId, LineNumber),
        UNIQUE (SalesOrderLineId, ProductId),
        UNIQUE (SalesOrderLineId, ProductId, WarehouseId),
        UNIQUE (SalesOrderLineId, SalesOrderId)
    );

    -- Link outstanding customer demand to inbound supply.

    CREATE TABLE dbo.OrderSupplyAllocations (
        SupplyAllocationId INT IDENTITY PRIMARY KEY,
        SalesOrderLineId INT NOT NULL,
        PurchaseOrderLineId INT NOT NULL,
        ProductId INT NOT NULL,
        AllocatedQuantity DECIMAL(18,3) NOT NULL
            CHECK (AllocatedQuantity > 0),
        Status VARCHAR(20) NOT NULL
            CHECK (Status IN (
                'Expected', 'Received', 'Released', 'Cancelled'
            )),
        FOREIGN KEY (SalesOrderLineId, ProductId)
            REFERENCES dbo.SalesOrderLines(
                SalesOrderLineId, ProductId
            ),
        FOREIGN KEY (PurchaseOrderLineId, ProductId)
            REFERENCES dbo.PurchaseOrderLines(
                PurchaseOrderLineId, ProductId
            ),
        UNIQUE (SalesOrderLineId, PurchaseOrderLineId)
    );

    -- Reserve actual, physically received inventory.

    CREATE TABLE dbo.InventoryReservations (
        ReservationId INT IDENTITY PRIMARY KEY,
        SalesOrderLineId INT NOT NULL,
        ProductId INT NOT NULL,
        WarehouseId INT NOT NULL,
        LotId INT NOT NULL,
        ReservedQuantity DECIMAL(18,3) NOT NULL
            CHECK (ReservedQuantity > 0),
        ReservationDate DATETIME2 NOT NULL,
        Status VARCHAR(20) NOT NULL
            CHECK (Status IN (
                'Active', 'Consumed', 'Released', 'Cancelled'
            )),
        FOREIGN KEY (
            SalesOrderLineId, ProductId, WarehouseId
        )
            REFERENCES dbo.SalesOrderLines(
                SalesOrderLineId, ProductId, WarehouseId
            ),
        FOREIGN KEY (WarehouseId, LotId, ProductId)
            REFERENCES dbo.InventoryBalances(
                WarehouseId, LotId, ProductId
            ),
        UNIQUE (ReservationId, SalesOrderLineId)
    );

    -- =============================================
    -- SHIPMENTS
    -- =============================================

    CREATE TABLE dbo.Shipments (
        ShipmentId INT IDENTITY PRIMARY KEY,
        ShipmentNumber VARCHAR(30) NOT NULL UNIQUE,
        SalesOrderId INT NOT NULL
            REFERENCES dbo.SalesOrders(SalesOrderId),
        WarehouseId INT NOT NULL
            REFERENCES dbo.Warehouses(WarehouseId),
        CarrierId INT
            REFERENCES dbo.Carriers(CarrierId),
        TrackingNumber VARCHAR(100),
        PlannedShipDate DATE NOT NULL,
        ActualShipDate DATE,
        EstimatedDeliveryDate DATE,
        ActualDeliveryDate DATE,
        Status VARCHAR(30) NOT NULL
            CHECK (Status IN (
                'Pending', 'Released', 'Picking', 'Packed',
                'Shipped', 'In Transit', 'Delivered',
                'Ready for Pickup', 'Picked Up', 'Cancelled'
            )),
        UNIQUE (ShipmentId, SalesOrderId)
    );

    CREATE TABLE dbo.ShipmentLines (
        ShipmentLineId INT IDENTITY PRIMARY KEY,
        ShipmentId INT NOT NULL,
        SalesOrderId INT NOT NULL,
        SalesOrderLineId INT NOT NULL,
        ReservationId INT NOT NULL,
        ShippedQuantity DECIMAL(18,3) NOT NULL
            CHECK (ShippedQuantity > 0),
        FOREIGN KEY (ShipmentId, SalesOrderId)
            REFERENCES dbo.Shipments(ShipmentId, SalesOrderId),
        FOREIGN KEY (SalesOrderLineId, SalesOrderId)
            REFERENCES dbo.SalesOrderLines(
                SalesOrderLineId, SalesOrderId
            ),
        FOREIGN KEY (ReservationId, SalesOrderLineId)
            REFERENCES dbo.InventoryReservations(
                ReservationId, SalesOrderLineId
            )
    );

    CREATE TABLE dbo.ShipmentEvents (
        ShipmentEventId BIGINT IDENTITY PRIMARY KEY,
        ShipmentId INT NOT NULL
            REFERENCES dbo.Shipments(ShipmentId),
        EventDate DATETIME2 NOT NULL,
        EventType VARCHAR(50) NOT NULL,
        EventDescription NVARCHAR(500),
        ExternalEventKey VARCHAR(100) NOT NULL UNIQUE
    );

    CREATE TABLE dbo.FreightCharges (
        FreightChargeId INT IDENTITY PRIMARY KEY,
        ShipmentId INT NOT NULL
            REFERENCES dbo.Shipments(ShipmentId),
        ChargeType VARCHAR(30) NOT NULL,
        Amount DECIMAL(19,2) NOT NULL
            CHECK (Amount >= 0),
        CurrencyCode CHAR(3) NOT NULL
    );

    -- =============================================
    -- SALES INVOICES AND ACCOUNTS RECEIVABLE
    -- =============================================

    CREATE TABLE dbo.SalesInvoices (
        SalesInvoiceId INT IDENTITY PRIMARY KEY,
        InvoiceNumber VARCHAR(30) NOT NULL UNIQUE,
        SalesOrderId INT NOT NULL
            REFERENCES dbo.SalesOrders(SalesOrderId),
        InvoiceDate DATE NOT NULL,
        CurrencyCode CHAR(3) NOT NULL,
        UNIQUE (SalesInvoiceId, SalesOrderId)
    );

    CREATE TABLE dbo.SalesInvoiceLines (
        SalesInvoiceLineId INT IDENTITY PRIMARY KEY,
        SalesInvoiceId INT NOT NULL,
        SalesOrderId INT NOT NULL,
        SalesOrderLineId INT NOT NULL,
        Quantity DECIMAL(18,3) NOT NULL CHECK (Quantity > 0),
        UnitPrice DECIMAL(19,4) NOT NULL CHECK (UnitPrice >= 0),
        TaxAmount DECIMAL(19,2) NOT NULL DEFAULT 0
            CHECK (TaxAmount >= 0),
        FOREIGN KEY (SalesInvoiceId, SalesOrderId)
            REFERENCES dbo.SalesInvoices(
                SalesInvoiceId, SalesOrderId
            ),
        FOREIGN KEY (SalesOrderLineId, SalesOrderId)
            REFERENCES dbo.SalesOrderLines(
                SalesOrderLineId, SalesOrderId
            )
    );

    CREATE TABLE dbo.AccountsReceivable (
        ReceivableId INT IDENTITY PRIMARY KEY,
        SalesInvoiceId INT NOT NULL UNIQUE
            REFERENCES dbo.SalesInvoices(SalesInvoiceId),
        DueDate DATE NOT NULL,
        OriginalAmount DECIMAL(19,2) NOT NULL
            CHECK (OriginalAmount >= 0)
    );

    CREATE TABLE dbo.CustomerPayments (
        CustomerPaymentId INT IDENTITY PRIMARY KEY,
        PaymentReference VARCHAR(50) NOT NULL UNIQUE,
        CustomerId INT NOT NULL
            REFERENCES dbo.Customers(CustomerId),
        PaymentDate DATE NOT NULL,
        Amount DECIMAL(19,2) NOT NULL CHECK (Amount > 0),
        CurrencyCode CHAR(3) NOT NULL
    );

    CREATE TABLE dbo.CustomerPaymentApplications (
        CustomerPaymentId INT NOT NULL
            REFERENCES dbo.CustomerPayments(CustomerPaymentId),
        ReceivableId INT NOT NULL
            REFERENCES dbo.AccountsReceivable(ReceivableId),
        AppliedAmount DECIMAL(19,2) NOT NULL
            CHECK (AppliedAmount > 0),
        PRIMARY KEY (CustomerPaymentId, ReceivableId)
    );

    -- =============================================
    -- SUPPLIER INVOICES AND ACCOUNTS PAYABLE
    -- =============================================

    CREATE TABLE dbo.SupplierInvoices (
        SupplierInvoiceId INT IDENTITY PRIMARY KEY,
        PurchaseOrderId INT NOT NULL
            REFERENCES dbo.PurchaseOrders(PurchaseOrderId),
        InvoiceNumber VARCHAR(50) NOT NULL,
        InvoiceDate DATE NOT NULL,
        CurrencyCode CHAR(3) NOT NULL,
        UNIQUE (PurchaseOrderId, InvoiceNumber)
    );

    CREATE TABLE dbo.SupplierInvoiceLines (
        SupplierInvoiceLineId INT IDENTITY PRIMARY KEY,
        SupplierInvoiceId INT NOT NULL
            REFERENCES dbo.SupplierInvoices(SupplierInvoiceId),
        PurchaseOrderLineId INT NOT NULL
            REFERENCES dbo.PurchaseOrderLines(PurchaseOrderLineId),
        Quantity DECIMAL(18,3) NOT NULL CHECK (Quantity > 0),
        UnitCost DECIMAL(19,4) NOT NULL CHECK (UnitCost >= 0),
        TaxAmount DECIMAL(19,2) NOT NULL DEFAULT 0
            CHECK (TaxAmount >= 0)
    );

    CREATE TABLE dbo.AccountsPayable (
        PayableId INT IDENTITY PRIMARY KEY,
        SupplierInvoiceId INT NOT NULL UNIQUE
            REFERENCES dbo.SupplierInvoices(SupplierInvoiceId),
        DueDate DATE NOT NULL,
        OriginalAmount DECIMAL(19,2) NOT NULL
            CHECK (OriginalAmount >= 0)
    );

    CREATE TABLE dbo.SupplierPayments (
        SupplierPaymentId INT IDENTITY PRIMARY KEY,
        PaymentReference VARCHAR(50) NOT NULL UNIQUE,
        SupplierId INT NOT NULL
            REFERENCES dbo.Suppliers(SupplierId),
        PaymentDate DATE NOT NULL,
        Amount DECIMAL(19,2) NOT NULL CHECK (Amount > 0),
        CurrencyCode CHAR(3) NOT NULL
    );

    CREATE TABLE dbo.SupplierPaymentApplications (
        SupplierPaymentId INT NOT NULL
            REFERENCES dbo.SupplierPayments(SupplierPaymentId),
        PayableId INT NOT NULL
            REFERENCES dbo.AccountsPayable(PayableId),
        AppliedAmount DECIMAL(19,2) NOT NULL
            CHECK (AppliedAmount > 0),
        PRIMARY KEY (SupplierPaymentId, PayableId)
    );

    CREATE TABLE dbo.ExchangeRates (
        RateDate DATE NOT NULL,
        CurrencyCode CHAR(3) NOT NULL,
        RateToCAD DECIMAL(18,8) NOT NULL
            CHECK (RateToCAD > 0),
        PRIMARY KEY (RateDate, CurrencyCode)
    );

    -- =============================================
    -- OPERATIONAL AUDITING
    -- =============================================

    CREATE TABLE dbo.OrderStatusHistory (
        HistoryId BIGINT IDENTITY PRIMARY KEY,
        SalesOrderId INT NOT NULL
            REFERENCES dbo.SalesOrders(SalesOrderId),
        PreviousStatus VARCHAR(30),
        NewStatus VARCHAR(30) NOT NULL,
        ChangedAt DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
        ChangedBy NVARCHAR(100) NOT NULL,
        Reason NVARCHAR(500)
    );

    CREATE TABLE dbo.FulfilmentExceptions (
        ExceptionId BIGINT IDENTITY PRIMARY KEY,
        SalesOrderLineId INT NOT NULL
            REFERENCES dbo.SalesOrderLines(SalesOrderLineId),
        ExceptionType VARCHAR(50) NOT NULL,
        Description NVARCHAR(500) NOT NULL,
        DetectedAt DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
        Status VARCHAR(20) NOT NULL DEFAULT 'Open'
            CHECK (Status IN ('Open', 'Resolved', 'Dismissed')),
        ResolvedAt DATETIME2
    );

    -- =============================================
    -- QUERY PERFORMANCE INDEXES
    -- =============================================

    CREATE INDEX IX_SalesOrders_Customer
        ON dbo.SalesOrders(CustomerId, OrderDate);

    CREATE INDEX IX_SalesOrders_Status
        ON dbo.SalesOrders(Status, RequestedDeliveryDate);

    CREATE INDEX IX_SalesOrderLines_Fulfilment
        ON dbo.SalesOrderLines(
            Status, PlannedShipDate, ProductId, WarehouseId
        );

    CREATE INDEX IX_PurchaseOrderLines_Inbound
        ON dbo.PurchaseOrderLines(
            ProductId, WarehouseId, ConfirmedArrivalDate
        );

    CREATE INDEX IX_InventoryLots_Expiry
        ON dbo.InventoryLots(
            ProductId, QualityStatus, ExpiryDate
        );

    CREATE INDEX IX_InventoryReservations_Availability
        ON dbo.InventoryReservations(
            WarehouseId, LotId, Status
        )
        INCLUDE (ReservedQuantity);

    CREATE INDEX IX_PurchaseReceiptLines_Lot
        ON dbo.PurchaseReceiptLines(LotId);

    CREATE INDEX IX_ShipmentEvents_History
        ON dbo.ShipmentEvents(ShipmentId, EventDate);

    CREATE INDEX IX_AccountsReceivable_DueDate
        ON dbo.AccountsReceivable(DueDate);

    CREATE INDEX IX_AccountsPayable_DueDate
        ON dbo.AccountsPayable(DueDate);

    CREATE UNIQUE INDEX UX_FulfilmentExceptions_Open
        ON dbo.FulfilmentExceptions(
            SalesOrderLineId, ExceptionType
        )
        WHERE Status = 'Open';

    COMMIT TRANSACTION;

    PRINT 'Distribution ERP schema created successfully.';

END TRY
BEGIN CATCH

    IF @@TRANCOUNT > 0
        ROLLBACK TRANSACTION;

    THROW;

END CATCH;