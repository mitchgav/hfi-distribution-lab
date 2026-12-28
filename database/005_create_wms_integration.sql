SET NOCOUNT ON;
SET XACT_ABORT ON;

IF DB_NAME() <> 'HfiDistributionLab'
    THROW 52000, 'Incorrect database selected.', 1;

BEGIN TRY
    BEGIN TRANSACTION;

    IF OBJECT_ID('dbo.WmsOutboundRequests','U') IS NULL
    CREATE TABLE dbo.WmsOutboundRequests (
        WmsRequestId BIGINT IDENTITY PRIMARY KEY,
        ExternalEventKey VARCHAR(100) NOT NULL UNIQUE,
        ReservationId INT NOT NULL UNIQUE,
        SalesOrderLineId INT NOT NULL,
        SalesOrderNumber VARCHAR(30) NOT NULL,
        WarehouseCode VARCHAR(20) NOT NULL,
        ProductCode VARCHAR(30) NOT NULL,
        LotNumber VARCHAR(50) NOT NULL,
        RequestedQuantity DECIMAL(18,3) NOT NULL CHECK (RequestedQuantity>0),
        PlannedShipDate DATE NOT NULL,
        PayloadJson NVARCHAR(MAX) NOT NULL CHECK (ISJSON(PayloadJson)=1),
        CreatedAt DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
        FOREIGN KEY (ReservationId,SalesOrderLineId)
            REFERENCES dbo.InventoryReservations(ReservationId,SalesOrderLineId)
    );

    IF OBJECT_ID('dbo.WmsAcknowledgements','U') IS NULL
    CREATE TABLE dbo.WmsAcknowledgements (
        WmsAcknowledgementId BIGINT IDENTITY PRIMARY KEY,
        WmsRequestId BIGINT NOT NULL UNIQUE REFERENCES dbo.WmsOutboundRequests(WmsRequestId),
        ExternalEventKey VARCHAR(100) NOT NULL UNIQUE,
        AcknowledgementStatus VARCHAR(20) NOT NULL
            CHECK (AcknowledgementStatus IN ('Accepted','Rejected')),
        AcknowledgedQuantity DECIMAL(18,3) NOT NULL CHECK (AcknowledgedQuantity>=0),
        AcknowledgedLotNumber VARCHAR(50) NOT NULL,
        Detail NVARCHAR(500),
        ReceivedAt DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
    );

    -- Simulated independent WMS snapshot. Differences are allowed by design.
    IF OBJECT_ID('dbo.WmsInventorySnapshot','U') IS NULL
    CREATE TABLE dbo.WmsInventorySnapshot (
        SnapshotDate DATE NOT NULL,
        WarehouseId INT NOT NULL REFERENCES dbo.Warehouses(WarehouseId),
        LotId INT NOT NULL REFERENCES dbo.InventoryLots(LotId),
        ProductId INT NOT NULL,
        SnapshotQuantity DECIMAL(18,3) NOT NULL CHECK (SnapshotQuantity>=0),
        PRIMARY KEY (SnapshotDate,WarehouseId,LotId),
        FOREIGN KEY (LotId,ProductId) REFERENCES dbo.InventoryLots(LotId,ProductId)
    );

    COMMIT TRANSACTION;
    PRINT 'PASS: WMS integration tables created or already present.';
END TRY
BEGIN CATCH
    IF @@TRANCOUNT>0 ROLLBACK TRANSACTION;
    THROW;
END CATCH;
