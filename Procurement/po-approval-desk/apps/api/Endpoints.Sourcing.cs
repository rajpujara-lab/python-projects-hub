using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;
using PoDesk.Contracts;
using PoDesk.Domain;
using PoDesk.Domain.Entities;
using PoDesk.Domain.Services;

namespace PoDesk.Api.Endpoints;

public static class SourcingEndpoints
{
    public static void Map(RouteGroupBuilder api)
    {
        MapRequisitions(api);
        MapApprovals(api);
        MapRfqs(api);
    }

    private static void MapRequisitions(RouteGroupBuilder api)
    {
        var g = api.MapGroup("/requisitions").WithTags("Requisitions");

        g.MapGet("/", async (string? status, bool? mine, int? limit, RequisitionService svc, PoDbContext db, Mapper m, ActorContext actor) =>
        {
            var q = await svc.VisibleAsync(db.Requisitions.AsNoTracking());
            if (Ep.TryEnum<PrStatus>(status, out var st)) q = q.Where(p => p.Status == st);
            if (mine == true) { var me = actor.RequireUserId(); q = q.Where(p => p.RequesterId == me); }
            var ids = await q.OrderByDescending(p => p.CreatedAt).Take(Math.Clamp(limit ?? 200, 1, 500)).Select(p => p.Id).ToListAsync();
            return await m.PrsAsync(ids, false);
        });

        g.MapGet("/{id:guid}", async (Guid id, RequisitionService svc, Mapper m) =>
        {
            await svc.GetVisibleAsync(id);
            return await m.PrAsync(id);
        });

        g.MapPost("/", async (SavePrRequest req, UnitOfWork uow, RequisitionService svc, Mapper m) =>
        {
            var id = await uow.RunAsync(async () => (await svc.CreateAsync(req)).Id);
            return Results.Created($"/api/v1/requisitions/{id}", await m.PrAsync(id));
        });

        g.MapPut("/{id:guid}", async (Guid id, SavePrRequest req, UnitOfWork uow, RequisitionService svc, Mapper m) =>
        {
            await uow.RunAsync(async () => await svc.UpdateAsync(id, req));
            return await m.PrAsync(id);
        });

        g.MapPost("/{id:guid}/submit", async (Guid id, UnitOfWork uow, RequisitionService svc, Mapper m) =>
        {
            await uow.RunAsync(async () => await svc.SubmitAsync(id));
            return await m.PrAsync(id);
        });

        g.MapPost("/{id:guid}/cancel", async (Guid id, ReviewRequest? req, UnitOfWork uow, RequisitionService svc, Mapper m) =>
        {
            await uow.RunAsync(async () => await svc.CancelAsync(id, req?.Comment));
            return await m.PrAsync(id);
        });

        g.MapPost("/{id:guid}/attachments", async (Guid id, IFormFile file, UnitOfWork uow, RequisitionService svc, Mapper m) =>
        {
            using var ms = new MemoryStream();
            await file.CopyToAsync(ms);
            var bytes = ms.ToArray();
            await uow.RunAsync(async () => await svc.AddAttachmentAsync(id, file.FileName, file.ContentType, bytes));
            return Results.Created($"/api/v1/requisitions/{id}", await m.PrAsync(id));
        }).DisableAntiforgery();

        g.MapGet("/{id:guid}/attachments/{attachmentId:guid}", async (Guid id, Guid attachmentId, RequisitionService svc, PoDbContext db) =>
        {
            await svc.GetVisibleAsync(id);
            var a = await db.Attachments.AsNoTracking().SingleOrDefaultAsync(x => x.Id == attachmentId && x.EntityId == id) ?? throw DomainException.NotFound("Attachment", attachmentId);
            return Results.File(a.Content, a.ContentType, a.FileName);
        });
    }

    private static void MapApprovals(RouteGroupBuilder api)
    {
        var g = api.MapGroup("/approvals").WithTags("Approvals");

        g.MapGet("/inbox", async (ApprovalService svc, Mapper m, ActorContext actor) =>
            await m.StepDtosAsync(await svc.InboxAsync(actor.RequireUserId())));

        g.MapGet("/steps", async (SubjectType type, Guid subjectId, Mapper m, RequisitionService prs, PurchaseOrderService pos, PoDbContext db) =>
        {
            if (type == SubjectType.Requisition) await prs.GetVisibleAsync(subjectId);
            else
            {
                var co = await db.ChangeOrders.AsNoTracking().SingleOrDefaultAsync(c => c.Id == subjectId) ?? throw DomainException.NotFound("Change order", subjectId);
                await pos.GetVisibleAsync(co.PoId);
            }
            return await m.StepsAsync(type, [subjectId]);
        });

        foreach (var (route, decision) in new[] { ("approve", ApprovalDecision.Approve), ("reject", ApprovalDecision.Reject), ("request-changes", ApprovalDecision.RequestChanges) })
        {
            g.MapPost($"/steps/{{id:guid}}/{route}", async (Guid id, DecisionRequest? req, ApprovalWorkflow flow, Mapper m, PoDbContext db) =>
            {
                await flow.DecideAsync(id, decision, req?.Comment);
                var step = await db.ApprovalSteps.AsNoTracking().SingleAsync(s => s.Id == id);
                return (await m.StepDtosAsync([step])).Single();
            });
        }
    }

    private static void MapRfqs(RouteGroupBuilder api)
    {
        var g = api.MapGroup("/rfqs").WithTags("RFQ");

        g.MapGet("/", async (RfqService svc, Mapper m) => await m.RfqsAsync((await svc.ListAsync()).Select(r => r.Id).ToList()));

        g.MapGet("/{id:guid}", async (Guid id, RfqService svc, Mapper m) =>
        {
            await svc.GetAsync(id);
            return await m.RfqAsync(id);
        });

        g.MapPost("/", async (CreateRfqRequest req, UnitOfWork uow, RfqService svc, Mapper m) =>
        {
            var id = await uow.RunAsync(async () => (await svc.CreateAsync(req)).Id);
            return Results.Created($"/api/v1/rfqs/{id}", await m.RfqAsync(id));
        });

        g.MapPost("/{id:guid}/quotes", async (Guid id, SubmitQuoteRequest req, UnitOfWork uow, RfqService svc, Mapper m, PoDbContext db) =>
        {
            var qid = await uow.RunAsync(async () => (await svc.SubmitQuoteAsync(id, req)).Id);
            var q = await db.Quotes.AsNoTracking().Include(x => x.Lines).SingleAsync(x => x.Id == qid);
            var rfq = await db.Rfqs.AsNoTracking().SingleAsync(r => r.Id == id);
            return Results.Created($"/api/v1/rfqs/{id}/quotes/{qid}", await m.QuoteAsync(q, rfq.PrId));
        });

        // Vendors only ever see their own quote; the buying side sees quotes only after the deadline (sealed bidding).
        g.MapGet("/{id:guid}/quotes", async (Guid id, RfqService svc, Mapper m, ActorContext actor) =>
        {
            var rfq = await svc.GetAsync(id);
            var quotes = rfq.Quotes.Where(q => q.Status != QuoteStatus.Withdrawn);
            if (actor.InRole(Roles.VendorUser)) quotes = quotes.Where(q => q.VendorId == actor.VendorId);
            else if (svc.IsSealed(rfq)) throw DomainException.Forbidden("rfq_sealed", "Bids are sealed until the deadline has passed.");
            var result = new List<QuoteDto>();
            foreach (var q in quotes) result.Add(await m.QuoteAsync(q, rfq.PrId));
            return result;
        });

        g.MapGet("/{id:guid}/comparison", async (Guid id, RfqService svc, Mapper m) =>
        {
            var cmp = await svc.CompareAsync(id);
            var rfq = await m.RfqAsync(id);
            var quotes = new List<QuoteDto>();
            foreach (var c in cmp) quotes.Add(await m.QuoteAsync(c.Quote, rfq.PrId, c));
            return new ComparisonDto(rfq, quotes, "Score = 60% price + 25% delivery speed + 15% warranty (normalised to the best offer).");
        });

        g.MapPost("/{id:guid}/award", async (Guid id, AwardRequest req, UnitOfWork uow, RfqService svc, Mapper m) =>
        {
            await uow.RunAsync(async () => await svc.AwardAsync(id, req));
            return await m.RfqAsync(id);
        });

        g.MapPost("/{id:guid}/cancel", async (Guid id, ReviewRequest? req, UnitOfWork uow, RfqService svc, Mapper m) =>
        {
            await uow.RunAsync(async () => await svc.CancelAsync(id, req?.Comment));
            return await m.RfqAsync(id);
        });
    }
}
