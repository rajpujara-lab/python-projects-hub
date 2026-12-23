using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using PoDesk.Contracts;
using PoDesk.Domain;
using PoDesk.Domain.Entities;
using PoDesk.Domain.Services;

namespace PoDesk.Api.Endpoints;

public static class FulfilmentEndpoints
{
    public static void Map(RouteGroupBuilder api)
    {
        MapPurchaseOrders(api);
        MapInvoices(api);
        MapOps(api);
    }

    private static void MapPurchaseOrders(RouteGroupBuilder api)
    {
        var g = api.MapGroup("/purchase-orders").WithTags("Purchase orders");

        g.MapGet("/", async (string? status, PurchaseOrderService svc, PoDbContext db, Mapper m) =>
        {
            var q = await svc.VisibleAsync(db.PurchaseOrders.AsNoTracking());
            if (Ep.TryEnum<PoStatus>(status, out var st)) q = q.Where(p => p.Status == st);
            var ids = await q.OrderByDescending(p => p.IssuedAt).Take(300).Select(p => p.Id).ToListAsync();
            return await m.PosAsync(ids);
        });

        g.MapGet("/{id:guid}", async (Guid id, PurchaseOrderService svc, Mapper m) =>
        {
            await svc.GetVisibleAsync(id);
            return await m.PoAsync(id);
        });

        g.MapPost("/", async (CreatePoRequest req, UnitOfWork uow, PurchaseOrderService svc, Mapper m) =>
        {
            var id = await uow.RunAsync(async () => (await svc.CreateAsync(req)).Id);
            return Results.Created($"/api/v1/purchase-orders/{id}", await m.PoAsync(id));
        });

        g.MapGet("/{id:guid}/pdf", async (Guid id, PurchaseOrderService svc) =>
        {
            var po = await svc.GetVisibleAsync(id);
            return Results.File(PoDocument.Pdf(po, po.Vendor!, po.Pr!), "application/pdf", $"{po.Number}.pdf");
        });

        g.MapGet("/{id:guid}/print", async (Guid id, PurchaseOrderService svc) =>
        {
            var po = await svc.GetVisibleAsync(id);
            return Results.Content(PoDocument.Html(po, po.Vendor!, po.Pr!), "text/html");
        });

        g.MapPost("/{id:guid}/acknowledge", async (Guid id, UnitOfWork uow, PurchaseOrderService svc, Mapper m) =>
        {
            await uow.RunAsync(async () => await svc.AcknowledgeAsync(id));
            return await m.PoAsync(id);
        });

        g.MapPost("/{id:guid}/cancel", async (Guid id, ReviewRequest req, UnitOfWork uow, PurchaseOrderService svc, Mapper m) =>
        {
            await uow.RunAsync(async () => await svc.CancelAsync(id, req.Comment ?? "Cancelled by procurement"));
            return await m.PoAsync(id);
        });

        g.MapPost("/{id:guid}/close", async (Guid id, ReviewRequest? req, UnitOfWork uow, PurchaseOrderService svc, Mapper m) =>
        {
            await uow.RunAsync(async () => await svc.CloseAsync(id, req?.Comment));
            return await m.PoAsync(id);
        });

        g.MapGet("/{id:guid}/versions", async (Guid id, PurchaseOrderService svc, PoDbContext db) =>
        {
            await svc.GetVisibleAsync(id);
            return (await db.PoVersions.AsNoTracking().Where(v => v.PoId == id).OrderBy(v => v.VersionNo).ToListAsync())
                .Select(v => new PoVersionDto(v.VersionNo, v.Reason, v.ChangedBy, v.CreatedAt, v.SnapshotJson));
        });

        g.MapPost("/{id:guid}/change-orders", async (Guid id, ChangeOrderRequest req, UnitOfWork uow, PurchaseOrderService svc, Mapper m, PoDbContext db) =>
        {
            var coId = await uow.RunAsync(async () => (await svc.RequestChangeOrderAsync(id, req)).Id);
            var co = await db.ChangeOrders.AsNoTracking().SingleAsync(c => c.Id == coId);
            return Results.Created($"/api/v1/purchase-orders/{id}/change-orders/{coId}", Mapper.ChangeOrder(co));
        });

        g.MapGet("/{id:guid}/change-orders", async (Guid id, PurchaseOrderService svc, PoDbContext db) =>
        {
            await svc.GetVisibleAsync(id);
            return (await db.ChangeOrders.AsNoTracking().Where(c => c.PoId == id).OrderBy(c => c.CreatedAt).ToListAsync()).Select(Mapper.ChangeOrder);
        });

        api.MapPost("/change-orders/{id:guid}/cancel", async (Guid id, UnitOfWork uow, PurchaseOrderService svc, PoDbContext db) =>
        {
            await uow.RunAsync(async () => await svc.CancelChangeOrderAsync(id));
            return Mapper.ChangeOrder(await db.ChangeOrders.AsNoTracking().SingleAsync(c => c.Id == id));
        }).WithTags("Purchase orders");

        g.MapGet("/{id:guid}/receipts", async (Guid id, ReceiptService svc, PurchaseOrderService pos) =>
        {
            var list = await svc.ListAsync(id);
            var po = await pos.GetVisibleAsync(id);
            var lines = po.Lines.ToDictionary(l => l.Id);
            return list.Select(r => Mapper.Receipt(r, lines));
        });

        g.MapPost("/{id:guid}/receipts", async (Guid id, CreateReceiptRequest req, UnitOfWork uow, ReceiptService svc, PoDbContext db, Mapper m) =>
        {
            var grnId = await uow.RunAsync(async () => (await svc.CreateAsync(id, req)).Id);
            var grn = await db.Receipts.AsNoTracking().Include(r => r.Lines).SingleAsync(r => r.Id == grnId);
            var lines = await db.PoLines.AsNoTracking().Where(l => l.PoId == id).ToDictionaryAsync(l => l.Id);
            return Results.Created($"/api/v1/purchase-orders/{id}/receipts/{grnId}", new { receipt = Mapper.Receipt(grn, lines), purchaseOrder = await m.PoAsync(id) });
        });

        g.MapPost("/{id:guid}/cancel-backorder", async (Guid id, CancelBackorderRequest req, UnitOfWork uow, ReceiptService svc, Mapper m) =>
        {
            await uow.RunAsync(async () => await svc.CancelBackorderAsync(id, req));
            return await m.PoAsync(id);
        });
    }

    private static void MapInvoices(RouteGroupBuilder api)
    {
        var g = api.MapGroup("/invoices").WithTags("Invoices");

        g.MapGet("/", async (string? status, Guid? poId, InvoiceService svc, PoDbContext db, Mapper m) =>
        {
            var q = await svc.VisibleAsync(db.Invoices.AsNoTracking());
            if (Ep.TryEnum<InvoiceStatus>(status, out var st)) q = q.Where(i => i.Status == st);
            if (poId is { } p) q = q.Where(i => i.PoId == p);
            var ids = await q.OrderByDescending(i => i.SubmittedAt).Take(300).Select(i => i.Id).ToListAsync();
            return await m.InvoicesAsync(ids);
        });

        // The discrepancy queue: invoices that failed three-way matching and await a human decision.
        g.MapGet("/discrepancy-queue", async (InvoiceService svc, PoDbContext db, Mapper m, ActorContext actor) =>
        {
            actor.RequireRole(Roles.ProcurementOfficer, Roles.FinanceApprover, Roles.Auditor, Roles.Admin);
            var q = await svc.VisibleAsync(db.Invoices.AsNoTracking());
            var ids = await q.Where(i => i.Status == InvoiceStatus.Exception).OrderBy(i => i.SubmittedAt).Select(i => i.Id).ToListAsync();
            return await m.InvoicesAsync(ids);
        });

        g.MapGet("/{id:guid}", async (Guid id, InvoiceService svc, Mapper m) =>
        {
            await svc.GetVisibleAsync(id);
            return await m.InvoiceAsync(id);
        });

        g.MapPost("/", async (CreateInvoiceRequest req, UnitOfWork uow, InvoiceService svc, Mapper m) =>
        {
            var id = await uow.RunAsync(async () => (await svc.CreateAsync(req)).Id);
            return Results.Created($"/api/v1/invoices/{id}", await m.InvoiceAsync(id));
        });

        g.MapPost("/{id:guid}/rematch", async (Guid id, UnitOfWork uow, InvoiceService svc, Mapper m) =>
        {
            await uow.RunAsync(async () => await svc.RematchAsync(id));
            return await m.InvoiceAsync(id);
        });

        g.MapPost("/{id:guid}/resolve", async (Guid id, ResolveInvoiceRequest req, UnitOfWork uow, InvoiceService svc, Mapper m) =>
        {
            await uow.RunAsync(async () => await svc.ResolveAsync(id, req));
            return await m.InvoiceAsync(id);
        });

        g.MapPost("/{id:guid}/ready-to-pay", async (Guid id, UnitOfWork uow, InvoiceService svc, Mapper m) =>
        {
            await uow.RunAsync(async () => await svc.MarkReadyToPayAsync(id));
            return await m.InvoiceAsync(id);
        });

        g.MapPost("/{id:guid}/release-payment", async (Guid id, PayInvoiceRequest req, UnitOfWork uow, InvoiceService svc, Mapper m) =>
        {
            await uow.RunAsync(async () => await svc.ReleasePaymentAsync(id, req));
            return await m.InvoiceAsync(id);
        });
    }

    private static void MapOps(RouteGroupBuilder api)
    {
        api.MapGet("/audit", async (string? entityType, Guid? entityId, string? action, string? actor, DateTime? from, DateTime? to, int? limit, int? offset,
            PoDbContext db, ActorContext ctx) =>
        {
            ctx.RequireRole(Roles.Auditor, Roles.Admin, Roles.FinanceApprover);
            var q = db.AuditEntries.AsNoTracking().AsQueryable();
            if (!string.IsNullOrWhiteSpace(entityType)) q = q.Where(a => a.EntityType == entityType);
            if (entityId is { } eid) q = q.Where(a => a.EntityId == eid);
            if (!string.IsNullOrWhiteSpace(action)) q = q.Where(a => a.Action.StartsWith(action));
            if (!string.IsNullOrWhiteSpace(actor)) q = q.Where(a => a.ActorEmail.Contains(actor));
            if (from is { } f) q = q.Where(a => a.Timestamp >= f);
            if (to is { } t) q = q.Where(a => a.Timestamp <= t);
            var total = await q.CountAsync();
            var size = Math.Clamp(limit ?? 100, 1, 500);
            var items = await q.OrderByDescending(a => a.Id).Skip(offset ?? 0).Take(size).ToListAsync();
            return new PagedResult<AuditDto>(items.Select(Mapper.Audit).ToList(), total, (offset ?? 0) / size + 1, size);
        }).WithTags("Audit");

        var n = api.MapGroup("/notifications").WithTags("Notifications");
        n.MapGet("/", async (bool? unread, PoDbContext db, ActorContext actor) =>
        {
            var me = actor.RequireUserId();
            var q = db.Notifications.AsNoTracking().Where(x => x.UserId == me);
            if (unread == true) q = q.Where(x => !x.IsRead);
            return (await q.OrderByDescending(x => x.CreatedAt).Take(100).ToListAsync()).Select(x => new NotificationDto(x.Id, x.Title, x.Body, x.Link, x.IsRead, x.CreatedAt));
        });
        n.MapPost("/{id:guid}/read", async (Guid id, PoDbContext db, ActorContext actor) =>
        {
            var me = actor.RequireUserId();
            await db.Notifications.Where(x => x.Id == id && x.UserId == me).ExecuteUpdateAsync(s => s.SetProperty(x => x.IsRead, true));
            return Results.NoContent();
        });
        n.MapPost("/read-all", async (PoDbContext db, ActorContext actor) =>
        {
            var me = actor.RequireUserId();
            await db.Notifications.Where(x => x.UserId == me && !x.IsRead).ExecuteUpdateAsync(s => s.SetProperty(x => x.IsRead, true));
            return Results.NoContent();
        });

        api.MapGet("/outbox", async (OutboxStatus? status, PoDbContext db, ActorContext actor) =>
        {
            actor.RequireRole(Roles.Admin, Roles.Auditor);
            var q = db.Outbox.AsNoTracking().AsQueryable();
            if (status is { } s) q = q.Where(o => o.Status == s);
            return (await q.OrderByDescending(o => o.CreatedAt).Take(200).ToListAsync())
                .Select(o => new OutboxDto(o.Id, o.Channel, o.Topic, o.RecipientUserId, o.Subject, o.Status, o.Attempts, o.CreatedAt, o.ProcessedAt, o.LastError));
        }).WithTags("Ops");

        api.MapGet("/dashboard", async (PoDbContext db, ApprovalService approvals, ActorContext actor, RequisitionService prs) =>
        {
            var me = actor.RequireUserId();
            var visible = await prs.VisibleAsync(db.Requisitions.AsNoTracking());
            var byStatus = (await visible.GroupBy(p => p.Status).Select(g => new { g.Key, Count = g.Count() }).ToListAsync())
                .ToDictionary(x => Json.Snake(x.Key.ToString()), x => x.Count);
            var inbox = (await approvals.InboxAsync(me)).Count;
            var exceptions = await db.Invoices.CountAsync(i => i.Status == InvoiceStatus.Exception);
            var pendingOutbox = await db.Outbox.CountAsync(o => o.Status == OutboxStatus.Pending);
            return new { requisitionsByStatus = byStatus, approvalInbox = inbox, invoiceExceptions = exceptions, pendingOutbox };
        }).WithTags("Ops");
    }
}
