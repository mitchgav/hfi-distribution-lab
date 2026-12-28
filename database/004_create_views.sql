SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO
CREATE OR ALTER VIEW dbo.vw_OrderOverview AS
SELECT o.*, c.CustomerNumber,c.CompanyName,c.CreditHold,a.City,a.ProvinceState,a.CountryCode,t.ModeCode,t.IsCustomerPickup
FROM dbo.SalesOrders o JOIN dbo.Customers c ON c.CustomerId=o.CustomerId
JOIN dbo.CustomerAddresses a ON a.AddressId=o.ShipToAddressId
JOIN dbo.TransportModes t ON t.TransportModeId=o.TransportModeId;
GO
CREATE OR ALTER VIEW dbo.vw_OrderLineFulfilment AS
SELECT l.*,o.SalesOrderNumber,o.CustomerId,o.Status AS OrderStatus,p.ProductCode,p.ProductName,p.BaseUnitCode,
COALESCE(r.ActiveQuantity,0) AS ReservedQuantity,COALESCE(s.ShippedQuantity,0) AS ShippedQuantity,
l.OrderedQuantity-COALESCE(s.ShippedQuantity,0) AS OutstandingQuantity,
l.OrderedQuantity-COALESCE(s.ShippedQuantity,0)-COALESCE(r.ActiveQuantity,0) AS UnallocatedQuantity
FROM dbo.SalesOrderLines l JOIN dbo.SalesOrders o ON o.SalesOrderId=l.SalesOrderId
JOIN dbo.Products p ON p.ProductId=l.ProductId
OUTER APPLY (SELECT SUM(ReservedQuantity) ActiveQuantity FROM dbo.InventoryReservations r WHERE r.SalesOrderLineId=l.SalesOrderLineId AND r.Status='Active') r
OUTER APPLY (SELECT SUM(sl.ShippedQuantity) ShippedQuantity FROM dbo.ShipmentLines sl JOIN dbo.Shipments s ON s.ShipmentId=sl.ShipmentId WHERE sl.SalesOrderLineId=l.SalesOrderLineId AND s.ActualShipDate IS NOT NULL AND s.Status<>'Cancelled') s;
GO
CREATE OR ALTER VIEW dbo.vw_InventoryAvailability AS
SELECT b.*,l.LotNumber,l.ManufacturingDate,l.ExpiryDate,l.QualityStatus,p.ProductCode,p.ProductName,
COALESCE(r.ReservedQuantity,0) AS ReservedQuantity,b.QuantityOnHand-COALESCE(r.ReservedQuantity,0) AS AvailableQuantity
FROM dbo.InventoryBalances b JOIN dbo.InventoryLots l ON l.LotId=b.LotId JOIN dbo.Products p ON p.ProductId=b.ProductId
OUTER APPLY (SELECT SUM(ReservedQuantity) ReservedQuantity FROM dbo.InventoryReservations r WHERE r.WarehouseId=b.WarehouseId AND r.LotId=b.LotId AND r.Status='Active') r;
GO
CREATE OR ALTER VIEW dbo.vw_InboundSupply AS
SELECT l.*,p.PurchaseOrderNumber,p.SupplierId,COALESCE(r.ReceivedQuantity,0) AS ReceivedQuantity,
l.OrderedQuantity-COALESCE(r.ReceivedQuantity,0) AS OutstandingQuantity,COALESCE(a.ExpectedQuantity,0) AS ExpectedAllocatedQuantity,
l.OrderedQuantity-COALESCE(r.ReceivedQuantity,0)-COALESCE(a.ExpectedQuantity,0) AS UncommittedQuantity
FROM dbo.PurchaseOrderLines l JOIN dbo.PurchaseOrders p ON p.PurchaseOrderId=l.PurchaseOrderId
OUTER APPLY (SELECT SUM(ReceivedQuantity) ReceivedQuantity FROM dbo.PurchaseReceiptLines r WHERE r.PurchaseOrderLineId=l.PurchaseOrderLineId) r
OUTER APPLY (SELECT SUM(AllocatedQuantity) ExpectedQuantity FROM dbo.OrderSupplyAllocations a WHERE a.PurchaseOrderLineId=l.PurchaseOrderLineId AND a.Status='Expected') a
WHERE l.Status IN ('Open','Partially Received') AND p.Status IN ('Open','Partially Received');
GO
CREATE OR ALTER VIEW dbo.vw_LotEligibility AS
SELECT f.SalesOrderLineId,f.SalesOrderId,f.ProductId,f.WarehouseId,i.LotId,i.LotNumber,i.ExpiryDate,i.QualityStatus,i.AvailableQuantity,
DATEDIFF(day,f.RequestedDeliveryDate,i.ExpiryDate) AS RemainingShelfLifeDays,f.MinimumShelfLifeDays,
COALESCE(c.RequiresSingleLot,0) AS RequiresSingleLot,
CAST(CASE WHEN i.QualityStatus='Released' AND i.ExpiryDate>=f.RequestedDeliveryDate AND DATEDIFF(day,f.RequestedDeliveryDate,i.ExpiryDate)>=f.MinimumShelfLifeDays AND (COALESCE(c.RequiresCertificateOfAnalysis,0)=0 OR EXISTS (SELECT 1 FROM dbo.LotQualityDocuments d WHERE d.LotId=i.LotId AND d.DocumentType IN ('COA','Certificate of Analysis'))) THEN 1 ELSE 0 END AS bit) AS IsQualityEligible
FROM dbo.vw_OrderLineFulfilment f JOIN dbo.vw_InventoryAvailability i ON i.ProductId=f.ProductId AND i.WarehouseId=f.WarehouseId
LEFT JOIN dbo.CustomerProductRequirements c ON c.CustomerId=f.CustomerId AND c.ProductId=f.ProductId
WHERE f.OrderStatus IN ('Open','Backorder','Allocated','Ready to Ship','Credit Hold','Quality Hold','Partially Shipped') AND f.OutstandingQuantity>0 AND f.Status NOT IN ('Cancelled','Closed');
GO
CREATE OR ALTER VIEW dbo.vw_ShipmentReleaseQueue AS
WITH checks AS (
SELECT f.*,o.AllowPartialShipment,o.CreditHold,o.IsCustomerPickup,
CASE WHEN f.PlannedShipDate<=CONVERT(date,'20261228',112) AND f.ReservedQuantity>0 AND f.ReservedQuantity<=f.OutstandingQuantity AND (o.AllowPartialShipment=1 OR f.ReservedQuantity=f.OutstandingQuantity)
AND NOT EXISTS (SELECT 1 FROM dbo.InventoryReservations r LEFT JOIN dbo.vw_LotEligibility e ON e.SalesOrderLineId=r.SalesOrderLineId AND e.LotId=r.LotId WHERE r.SalesOrderLineId=f.SalesOrderLineId AND r.Status='Active' AND (COALESCE(e.IsQualityEligible,0)=0 OR e.AvailableQuantity<0))
AND (NOT EXISTS (SELECT 1 FROM dbo.CustomerProductRequirements c WHERE c.CustomerId=f.CustomerId AND c.ProductId=f.ProductId AND c.RequiresSingleLot=1) OR (SELECT COUNT(DISTINCT r.LotId) FROM dbo.InventoryReservations r WHERE r.SalesOrderLineId=f.SalesOrderLineId AND r.Status='Active')=1)
THEN 1 ELSE 0 END AS CanRelease
FROM dbo.vw_OrderLineFulfilment f JOIN dbo.vw_OrderOverview o ON o.SalesOrderId=f.SalesOrderId
WHERE f.OutstandingQuantity>0 AND f.Status NOT IN ('Cancelled','Closed') AND o.Status IN ('Open','Backorder','Allocated','Ready to Ship','Partially Shipped') AND o.CreditHold=0)
SELECT c.* FROM checks c WHERE c.CanRelease=1 AND (c.AllowPartialShipment=1 OR NOT EXISTS (SELECT 1 FROM checks x WHERE x.SalesOrderId=c.SalesOrderId AND x.CanRelease=0));
GO
CREATE OR ALTER VIEW dbo.vw_CustomerReceivables AS
SELECT a.*,i.InvoiceNumber,i.InvoiceDate,i.CurrencyCode,o.CustomerId,c.CompanyName,COALESCE(p.PaidAmount,0) AS PaidAmount,a.OriginalAmount-COALESCE(p.PaidAmount,0) AS OutstandingAmount
FROM dbo.AccountsReceivable a JOIN dbo.SalesInvoices i ON i.SalesInvoiceId=a.SalesInvoiceId JOIN dbo.SalesOrders o ON o.SalesOrderId=i.SalesOrderId JOIN dbo.Customers c ON c.CustomerId=o.CustomerId
OUTER APPLY (SELECT SUM(AppliedAmount) PaidAmount FROM dbo.CustomerPaymentApplications p WHERE p.ReceivableId=a.ReceivableId) p;
GO
CREATE OR ALTER VIEW dbo.vw_SupplierPayables AS
SELECT a.*,i.InvoiceNumber,i.InvoiceDate,i.CurrencyCode,o.SupplierId,s.CompanyName,COALESCE(p.PaidAmount,0) AS PaidAmount,a.OriginalAmount-COALESCE(p.PaidAmount,0) AS OutstandingAmount
FROM dbo.AccountsPayable a JOIN dbo.SupplierInvoices i ON i.SupplierInvoiceId=a.SupplierInvoiceId JOIN dbo.PurchaseOrders o ON o.PurchaseOrderId=i.PurchaseOrderId JOIN dbo.Suppliers s ON s.SupplierId=o.SupplierId
OUTER APPLY (SELECT SUM(AppliedAmount) PaidAmount FROM dbo.SupplierPaymentApplications p WHERE p.PayableId=a.PayableId) p;
GO
SELECT name FROM sys.views WHERE name IN ('vw_OrderOverview','vw_OrderLineFulfilment','vw_InventoryAvailability','vw_InboundSupply','vw_LotEligibility','vw_ShipmentReleaseQueue','vw_CustomerReceivables','vw_SupplierPayables');
SELECT SalesOrderNumber,ProductCode,ReservedQuantity,PlannedShipDate FROM dbo.vw_ShipmentReleaseQueue WHERE SalesOrderNumber IN ('SO-008006','SO-008009');
GO
IF NOT EXISTS (SELECT 1 FROM dbo.vw_ShipmentReleaseQueue WHERE SalesOrderNumber='SO-008009') THROW 51000,'Expected same-day release missing.',1;
IF EXISTS (SELECT 1 FROM dbo.vw_ShipmentReleaseQueue WHERE SalesOrderNumber='SO-008006') THROW 51000,'Future-dated release incorrectly included.',1;
PRINT 'PASS: Shared views and dedicated release checks.';
GO
