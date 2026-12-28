SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;

IF DB_NAME() <> 'HfiDistributionLab'
    THROW 51000, 'Incorrect database selected.', 1;

-- Seed snapshot assertions. This script performs no writes.
IF (SELECT COUNT(*) FROM dbo.Customers) <> 500
 OR (SELECT COUNT(*) FROM dbo.Products) <> 750
 OR (SELECT COUNT(*) FROM dbo.SalesOrders) <> 10000
 OR (SELECT COUNT(*) FROM dbo.PurchaseOrders) <> 3000
    THROW 51001, 'Unexpected seed master/order counts.', 1;

-- Physical inventory must reconcile with the movement journal.
IF EXISTS (
    SELECT 1
    FROM dbo.InventoryBalances b
    LEFT JOIN (
        SELECT WarehouseId, LotId, SUM(QuantityChange) AS LedgerQuantity
        FROM dbo.InventoryTransactions GROUP BY WarehouseId, LotId
    ) j ON j.WarehouseId=b.WarehouseId AND j.LotId=b.LotId
    WHERE b.QuantityOnHand<>COALESCE(j.LedgerQuantity,0)
)
    THROW 51002, 'Inventory ledger does not reconcile.', 1;

IF EXISTS (
    SELECT 1
    FROM dbo.InventoryBalances b
    JOIN (
        SELECT WarehouseId, LotId, SUM(ReservedQuantity) AS Reserved
        FROM dbo.InventoryReservations
        WHERE Status='Active' GROUP BY WarehouseId,LotId
    ) r ON r.WarehouseId=b.WarehouseId AND r.LotId=b.LotId
    WHERE r.Reserved>b.QuantityOnHand
)
    THROW 51003, 'Physical stock overallocated.', 1;

IF EXISTS (
    SELECT 1 FROM dbo.InventoryReservations r
    JOIN dbo.SalesOrderLines l ON l.SalesOrderLineId=r.SalesOrderLineId
    JOIN dbo.InventoryLots i ON i.LotId=r.LotId
    WHERE r.Status IN ('Active','Consumed')
      AND (i.QualityStatus<>'Released'
        OR DATEDIFF(day,
            CASE WHEN l.RequestedDeliveryDate>CAST(r.ReservationDate AS date)
                 THEN l.RequestedDeliveryDate ELSE CAST(r.ReservationDate AS date) END,
            i.ExpiryDate)<l.MinimumShelfLifeDays
        OR NOT EXISTS (
            SELECT 1 FROM dbo.PurchaseReceiptLines rl
            JOIN dbo.PurchaseReceipts h ON h.ReceiptId=rl.ReceiptId
            WHERE rl.LotId=r.LotId AND h.WarehouseId=r.WarehouseId
              AND h.ReceiptDate<=CAST(r.ReservationDate AS date)
        ))
)
    THROW 51004, 'Reservation violates lot eligibility.', 1;

IF EXISTS (
    SELECT 1 FROM dbo.SalesOrderLines l
    JOIN dbo.SalesOrders o ON o.SalesOrderId=l.SalesOrderId
    JOIN dbo.CustomerProductRequirements c
      ON c.CustomerId=o.CustomerId AND c.ProductId=l.ProductId
    JOIN dbo.InventoryReservations r ON r.SalesOrderLineId=l.SalesOrderLineId
    WHERE r.Status IN ('Active','Consumed')
      AND c.RequiresCertificateOfAnalysis=1
      AND NOT EXISTS (
        SELECT 1 FROM dbo.LotQualityDocuments d
        WHERE d.LotId=r.LotId AND d.DocumentType='COA'
          AND d.ReceivedDate<=CAST(r.ReservationDate AS date)
      )
)
    THROW 51005, 'Required COA missing.', 1;

IF EXISTS (
    SELECT 1 FROM dbo.SalesOrderLines l
    JOIN dbo.InventoryReservations r ON r.SalesOrderLineId=l.SalesOrderLineId
    WHERE r.Status IN ('Active','Consumed')
    GROUP BY l.SalesOrderLineId,l.OrderedQuantity
    HAVING SUM(r.ReservedQuantity)>l.OrderedQuantity
)
    THROW 51006, 'Sales order demand overallocated.', 1;

IF EXISTS (
    SELECT 1 FROM dbo.PurchaseReceiptLines r
    JOIN dbo.PurchaseReceipts h ON h.ReceiptId=r.ReceiptId
    JOIN dbo.PurchaseOrderLines p ON p.PurchaseOrderLineId=r.PurchaseOrderLineId
    JOIN dbo.PurchaseOrders po ON po.PurchaseOrderId=p.PurchaseOrderId
    JOIN dbo.InventoryLots l ON l.LotId=r.LotId
    WHERE p.PurchaseOrderId<>h.PurchaseOrderId OR p.WarehouseId<>h.WarehouseId
       OR l.SupplierId<>po.SupplierId OR h.ReceiptDate<l.ManufacturingDate
       OR h.ReceiptDate<po.OrderDate
)
    THROW 51007, 'Invalid purchase receipt provenance.', 1;

IF EXISTS (
    SELECT 1 FROM dbo.PurchaseOrderLines p
    OUTER APPLY (
        SELECT SUM(ReceivedQuantity) AS Quantity
        FROM dbo.PurchaseReceiptLines WHERE PurchaseOrderLineId=p.PurchaseOrderLineId
    ) r
    OUTER APPLY (
        SELECT SUM(AllocatedQuantity) AS Quantity
        FROM dbo.OrderSupplyAllocations
        WHERE PurchaseOrderLineId=p.PurchaseOrderLineId AND Status='Expected'
    ) a
    WHERE COALESCE(r.Quantity,0)+COALESCE(a.Quantity,0)>p.OrderedQuantity
)
    THROW 51008, 'Inbound quantity overallocated or overreceived.', 1;

IF EXISTS (
    SELECT 1 FROM dbo.InventoryReservations r
    OUTER APPLY (
        SELECT SUM(ShippedQuantity) AS Quantity FROM dbo.ShipmentLines s
        WHERE s.ReservationId=r.ReservationId
    ) s
    WHERE r.Status='Consumed' AND COALESCE(s.Quantity,0)<>r.ReservedQuantity
)
    THROW 51009, 'Consumed reservations do not match shipments.', 1;

IF EXISTS (
    SELECT 1 FROM dbo.ShipmentLines l
    JOIN dbo.Shipments s ON s.ShipmentId=l.ShipmentId
    JOIN dbo.InventoryReservations r ON r.ReservationId=l.ReservationId
    WHERE s.WarehouseId<>r.WarehouseId OR s.ActualShipDate<CAST(r.ReservationDate AS date)
)
    THROW 51010, 'Invalid shipment warehouse or dates.', 1;

IF EXISTS (
    SELECT 1 FROM dbo.AccountsReceivable a
    OUTER APPLY (
        SELECT SUM(ROUND(Quantity*UnitPrice,2)+TaxAmount) AS Total
        FROM dbo.SalesInvoiceLines WHERE SalesInvoiceId=a.SalesInvoiceId
    ) i
    OUTER APPLY (
        SELECT SUM(AppliedAmount) AS Applied FROM dbo.CustomerPaymentApplications
        WHERE ReceivableId=a.ReceivableId
    ) p
    WHERE a.OriginalAmount<>COALESCE(i.Total,0) OR COALESCE(p.Applied,0)>a.OriginalAmount
)
    THROW 51011, 'Receivables do not reconcile.', 1;

IF EXISTS (
    SELECT 1 FROM dbo.AccountsPayable a
    OUTER APPLY (
        SELECT SUM(ROUND(Quantity*UnitCost,2)+TaxAmount) AS Total
        FROM dbo.SupplierInvoiceLines WHERE SupplierInvoiceId=a.SupplierInvoiceId
    ) i
    OUTER APPLY (
        SELECT SUM(AppliedAmount) AS Applied FROM dbo.SupplierPaymentApplications
        WHERE PayableId=a.PayableId
    ) p
    WHERE a.OriginalAmount<>COALESCE(i.Total,0) OR COALESCE(p.Applied,0)>a.OriginalAmount
)
    THROW 51012, 'Payables do not reconcile.', 1;

IF EXISTS (
    SELECT 1 FROM dbo.CustomerPayments p
    JOIN dbo.CustomerPaymentApplications a ON a.CustomerPaymentId=p.CustomerPaymentId
    JOIN dbo.AccountsReceivable r ON r.ReceivableId=a.ReceivableId
    JOIN dbo.SalesInvoices i ON i.SalesInvoiceId=r.SalesInvoiceId
    JOIN dbo.SalesOrders o ON o.SalesOrderId=i.SalesOrderId
    WHERE p.CustomerId<>o.CustomerId OR p.CurrencyCode<>i.CurrencyCode
)
    THROW 51013, 'Customer payment applied to wrong account or currency.', 1;

IF EXISTS (
    SELECT 1 FROM dbo.SupplierPayments p
    JOIN dbo.SupplierPaymentApplications a ON a.SupplierPaymentId=p.SupplierPaymentId
    JOIN dbo.AccountsPayable r ON r.PayableId=a.PayableId
    JOIN dbo.SupplierInvoices i ON i.SupplierInvoiceId=r.SupplierInvoiceId
    JOIN dbo.PurchaseOrders o ON o.PurchaseOrderId=i.PurchaseOrderId
    WHERE p.SupplierId<>o.SupplierId OR p.CurrencyCode<>i.CurrencyCode
)
    THROW 51014, 'Supplier payment applied to wrong account or currency.', 1;

IF EXISTS (
    SELECT 1 FROM dbo.CustomerPayments p
    JOIN dbo.CustomerPaymentApplications a ON a.CustomerPaymentId=p.CustomerPaymentId
    GROUP BY p.CustomerPaymentId,p.Amount HAVING SUM(a.AppliedAmount)>p.Amount
) OR EXISTS (
    SELECT 1 FROM dbo.SupplierPayments p
    JOIN dbo.SupplierPaymentApplications a ON a.SupplierPaymentId=p.SupplierPaymentId
    GROUP BY p.SupplierPaymentId,p.Amount HAVING SUM(a.AppliedAmount)>p.Amount
)
    THROW 51015, 'Payment applied in excess of its amount.', 1;

-- Positive control: future-dated allocation and same-day shipment release.
IF NOT EXISTS (
    SELECT 1
    FROM dbo.SalesOrders o
    JOIN dbo.SalesOrderLines l ON l.SalesOrderId=o.SalesOrderId
    JOIN dbo.InventoryReservations r ON r.SalesOrderLineId=l.SalesOrderLineId
    WHERE o.SalesOrderNumber='SO-008006' AND o.Status='Allocated'
      AND l.Status='Allocated' AND l.PlannedShipDate>CAST('2026-12-28' AS date)
      AND r.Status='Active' AND r.ReservedQuantity=l.OrderedQuantity
)
    THROW 51016, 'Future shipment allocation scenario is missing.', 1;

IF NOT EXISTS (
    SELECT 1
    FROM dbo.SalesOrders o
    JOIN dbo.Customers c ON c.CustomerId=o.CustomerId
    JOIN dbo.TransportModes m ON m.TransportModeId=o.TransportModeId
    JOIN dbo.SalesOrderLines l ON l.SalesOrderId=o.SalesOrderId
    JOIN dbo.InventoryReservations r ON r.SalesOrderLineId=l.SalesOrderLineId
    JOIN dbo.InventoryLots i ON i.LotId=r.LotId
    WHERE o.SalesOrderNumber='SO-008009' AND o.Status='Ready to Ship'
      AND l.Status='Ready to Ship' AND l.PlannedShipDate=CAST('2026-12-28' AS date)
      AND r.Status='Active' AND r.ReservedQuantity=l.OrderedQuantity
      AND c.CreditHold=0 AND m.IsCustomerPickup=0 AND i.QualityStatus='Released'
      AND DATEDIFF(day,l.RequestedDeliveryDate,i.ExpiryDate)>=l.MinimumShelfLifeDays
)
    THROW 51017, 'Same-day shipment release scenario is missing.', 1;

PRINT 'PASS: All implemented ERP dataset assertions succeeded.';

SELECT 'Customers' AS TableName, COUNT(*) AS Records FROM dbo.Customers
UNION ALL SELECT 'Suppliers', COUNT(*) FROM dbo.Suppliers
UNION ALL SELECT 'Products', COUNT(*) FROM dbo.Products
UNION ALL SELECT 'Purchase orders', COUNT(*) FROM dbo.PurchaseOrders
UNION ALL SELECT 'Lots', COUNT(*) FROM dbo.InventoryLots
UNION ALL SELECT 'Sales orders', COUNT(*) FROM dbo.SalesOrders
UNION ALL SELECT 'Sales order lines', COUNT(*) FROM dbo.SalesOrderLines
UNION ALL SELECT 'Shipments', COUNT(*) FROM dbo.Shipments
UNION ALL SELECT 'Sales invoices', COUNT(*) FROM dbo.SalesInvoices
UNION ALL SELECT 'Supplier invoices', COUNT(*) FROM dbo.SupplierInvoices;

SELECT Status, COUNT(*) AS OrderCount
FROM dbo.SalesOrders GROUP BY Status ORDER BY OrderCount DESC;

-- Stable demonstration cases, intentionally kept outside random stock selection.
SELECT o.SalesOrderNumber, p.ProductCode, o.Status,
       l.Status AS LineStatus, l.MinimumShelfLifeDays,
       l.RequestedDeliveryDate, l.PlannedShipDate
FROM dbo.SalesOrders o
JOIN dbo.SalesOrderLines l ON l.SalesOrderId=o.SalesOrderId
JOIN dbo.Products p ON p.ProductId=l.ProductId
WHERE o.SalesOrderId BETWEEN 8001 AND 8009
ORDER BY o.SalesOrderId;
