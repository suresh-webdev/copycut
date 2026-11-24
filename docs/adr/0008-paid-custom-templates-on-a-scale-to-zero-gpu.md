# ADR 0008 — Free built-in templates; paid custom templates on a scale-to-zero GPU

**Status:** accepted · 2026-11-24 (proposed 2026-11-19) (direction set by the product owner: "~50 templates free; a
user who wants their own Reel turned into a template pays what the cloud costs; Google Play
billing, Razorpay too if the user prefers; Android first") · revised 2026-11-24: the owner pays
nothing out of pocket (free GPU work only from earned money, §1a), stays an individual developer
(no company), and payments and refunds run without manual handling (Play Billing only, §3)

## Context
ADR 0006 puts everything a user does with their own videos on the phone, so a free user costs
almost nothing. The one job that cannot run on the phone is the analyzer (`studio/analyzer`):
a Reel → template needs SAM 2.1, Florence-2, SigLIP 2 and shot detection, gigabytes of
weights and minutes of GPU time. Today templates are made only by us. Users want templates from
Reels they like, and the product owner wants that to pay for itself.

## Decision

### 1. What is free and what is paid
Agreed in chat 2026-11-19 ("that looks good"); free custom-template count set to 3 on
2026-11-24. Indian users pay small, clear amounts over UPI and rarely pay for subscriptions; a
free user costs us almost nothing because their work runs on the phone, so the free tier is
generous.
- **Free:** the built-in catalogue (target ~50 templates, made and checked by us, ADR 0006) and
  everything the phone does with them: matching, grading, preview, render, export. Free renders
  carry a small **"Made with <app name>" watermark** (every posted Reel advertises the app).
- **Up to 3 free custom templates per account** ("make a template from my Reel"), **only while
  the free pool has budget** (§1a). They cost about ₹5-15 each in GPU time (§8), so they are
  also guarded: verified email or Google sign-in, App Check / Play Integrity, and one free
  allowance per device as well as per account.
- **Paid, small one-time amounts** (prices in config, A/B tested in Play; examples, not decided):
  ₹19 remove the watermark from one Reel; ₹29-49 one more custom template (one credit).
- **Pass for frequent posters** (example ₹49/week or ₹99/month): no watermark + new templates
  every week.
- **Referrals:** when a referred friend makes their **first purchase**, both accounts get one
  free custom template (capped per account). Rewarding sign-ups would let fake accounts farm
  credits.
- **Later:** a business plan (shops, cafés, wedding videographers; e.g. ₹299-999/month: logo
  and brand colours, no watermark, priority jobs) if the survey (§7) shows these users exist.
- **No ads at first:** low Indian ad rates, ad SDKs collect user data (clashes with ADR 0005/0006
  and the Data safety answer), and they cheapen a creative app. Revisit "watch an ad for a free
  template" only if needed.
- Custom templates are private to the user who made them.
- **Watermark enforcement:** the render runs on the phone, so removal is an entitlement the
  server signs and the app checks; a cracked app can bypass it. Accepted: the watermark is
  marketing, not protection, and the GPU job (the real cost) is enforced on the server.
- **Android first.** Google Play developer account: one-time $25. Apple's developer programme
  ($99 a year, about ₹8,300) and an iOS app come later, as a separate decision.

### 1a. Funding rule: the owner pays nothing out of pocket
**Pay before compute; free only from what has been earned.**
- Everything on the phone (§1 "Free") costs ₹0 per user and stays unlimited.
- A **paid** custom template starts only after a verified purchase (§3), so every paid GPU job
  is covered, with margin, before it runs.
- **Free GPU jobs** (the free allowance, referral rewards) draw from a **free pool**: each month a
  fixed share of last month's net revenue (config, e.g. 20%) is added to it. The pool starts at
  ₹0 (no startup cloud credits: those programmes require a registered company). Until there is
  revenue, there are no free custom templates; they switch on by themselves once the pool has
  money.
- The server keeps the pool balance and the per-account credit ledger, and reserves a job's
  estimated cost (§8) before starting it. Pool empty → no free job; the app says so plainly:
  "Today's free slots are used up. Try tomorrow, or make it now for ₹29." A Google Cloud budget
  alert only warns and does not stop spending, so the ledger is the real limit; the GPU
  instance cap and the budget alert are backstops.
- **Pre-check before the GPU:** a cheap CPU-only check (probe, length, a few sampled frames:
  are there cuts, is it a supported style family) rejects Reels the analyzer would fail on, so
  no GPU time is spent on hopeless jobs and the user is not charged.
- **Fixed costs near zero:** API on Cloud Run scaled to zero, Firebase Auth free tier, GPU worker
  scaled to zero. **Database: Firestore free tier, not Cloud SQL** (decided 2026-11-24): an
  always-on Cloud SQL Postgres costs roughly ₹800+/month even idle; Firestore bills per
  operation and has a daily free quota (about 1 GiB stored, 50k reads, 20k writes, 20k deletes
  per day; check the current figures), and the app already uses Firebase. Unavoidable:
  domain (~₹1,000/year), Play account ($25 once).
- **How data sits in Firestore:** the project's `(default)` database (only that one has the
  free tier), Native mode, in the chosen region (fixed once created; Mumbai `asia-south1` for
  DPDP). Collections: `users/{uid}` (survey answers, entitlements), `users/{uid}/projects/{id}`
  (project JSON; the largest template today is ~115 KB, under the 1 MiB document limit),
  `.../projects/{id}/history/{n}` (undo steps as separate, capped documents, never one growing
  document), `users/{uid}/ledger/{entryId}` (credit grants and spends, append-only),
  `purchases/{orderId}` (idempotency for Play purchases), `pool/{month}` (free-pool balance),
  `jobs/{jobId}`, `tickets/{id}`. Credit spends, pool reservations and purchase grants run in
  Firestore **transactions**, so two requests can never spend the same credit. Template
  reference vectors, if larger, go to Cloud Storage next to the template, not into a document.
- **Access:** only `server/api` reads and writes Firestore (Admin SDK, its own service account);
  security rules deny all client access, so the app never touches the database directly and
  the API's ownership checks (IDOR tests) stay the one gate. Deleting an account deletes
  `users/{uid}` and all subcollections (Firestore does not cascade: the delete job walks them,
  and a test proves it).
- **Staying in the free tier:** reads are the quota that runs out first; the app caches
  templates and project lists and the API never lists whole collections. A budget alert covers
  Firestore too.
- Revenue that costs nothing to serve (watermark removal, the pass) fills the pool and pays for
  improving the system.

### 2. Price: a fixed credit, not a metered bill
Play products have fixed prices and users dislike variable ones. A credit's price covers:
measured cloud cost per Reel (§8) + failed jobs and refunds + the store fee + 18% GST + margin.
The price is set in config, never in code; it is revisited when §8 is measured again.

### 3. Payment and refunds: Google Play Billing only, no manual handling
The owner stays an **individual developer** (no company) and does not want to process payments
or refunds by hand. Google Play does the payment sheet, receipts, payment methods, fraud checks
and the refund flow; the server reacts automatically.
- **Google Play Billing** (required for digital goods in a Play app): consumable products for a
  credit (or pack) and for one-Reel watermark removal; a subscription for the pass. Inside Play's
  sheet the user can already pay with UPI / Google Pay, cards, Play balance or carrier billing
  (this is how games such as Shadow Fight take Google Pay).
- **Razorpay dropped.** User choice billing would only save about 4 points of fee, and it means
  KYC as a business, our own receipts, refunds, chargebacks and disputes by hand. Revisit only
  with a company and real volume.
- **The server grants credits only after verifying the purchase** (Play Developer API purchase
  token), once per purchase (idempotent), acknowledges it, and records it in an audit log (IDs
  and amounts only).
- **Refunds, all automatic:**
  1. **Failed job** → the credit is returned to the ledger at once (§4.5). No money moves; the
     user can use it again.
  2. **"Refund my unused credit"** button in the app (e.g. within 7 days of purchase, credit
     unused; rule in config and in the refund policy) → the server checks the ledger and calls
     the Play Developer API to refund the order; Play returns the money to the original payment
     method. No email, no manual step.
  3. **Refunds started outside the app** (Play's own refund request, a chargeback, the
     owner refunding in Play Console) → Play's real-time developer notifications (Pub/Sub) and
     the Voided Purchases API tell the server, which removes the unused credits or the
     entitlement automatically.
  4. A used credit (template delivered) is not refundable except where Play or the law requires;
     a poor template goes through "report a problem" (§5), and a refund decided there is one
     click in Play Console.
- **Pass (subscription):** Play handles renewals, cancellation, grace period and proration; the
  server reads the subscription state from Play (and its notifications), never stores card data.
- **Individual developer, things to verify before launch:** Play may show a personal
  developer's address publicly once the app sells anything (check the current rule; use an
  address you are comfortable publishing); payouts go to a personal bank account; income is
  personal income, and whether GST registration is needed for this turnover and who remits
  GST on Play sales must be checked with a chartered accountant.

### 4. The job ("query → response")
1. `POST /v1/custom-templates` with a credit (paid: a verified purchase; free: the allowance
   or a referral reward, only if the free pool covers it, §1a) → the API checks the upload's
   container, codec, size and duration with `copycut_media.probe` (limits in config: e.g.
   ≤ 90 s, ≤ 1080p proxy made on the phone), runs the CPU pre-check (§1a), reserves the credit
   (and pool budget for a free one), and returns a job ID and a signed upload URL (≤ 15 min).
2. A queue hands the job to a **Cloud Run GPU worker (NVIDIA L4) that scales to zero**: billed
   per second only while a job runs, no idle cost. The worker is sandboxed with no outbound
   internet (root CLAUDE.md §10), runs `studio/analyzer` unchanged, with a time limit and safe
   retries (idempotent, resumable).
3. The app polls `GET /v1/custom-templates/{id}` and gets a push notification (FCM) when done.
   The template (JSON + reference vectors) is stored under the user's account only.
4. **The uploaded Reel and every intermediate file are deleted when the job ends** (hard cap
   1 hour, ADR 0005). Only the measured structure is kept: timings, layout, text style, beats,
   vectors. Never the creator's clips, frames or music.
5. **Failure → the credit is returned automatically**, with a plain-language reason. Before
   paying, the user sees what the analyzer will not reproduce (its `warnings` from a cheap
   pre-check where possible); after, a "report a problem" button tied to the job ID, and the
   DPDP grievance contact.
6. Limits per account (jobs per day, concurrent jobs) and App Check / Play Integrity on every
   call.

### 5. Support: a form that reaches the owner by email
- **In the app** ("Help & feedback", also from a failed job) and **on the website** (contact
  form): topic (payment, custom template, bug, privacy / delete my data, copyright, other),
  message, reply-to email, optional job or purchase ID. In the app the account and app version
  are attached automatically; never media or project content unless the user attaches a
  screenshot themselves.
- `POST /v1/support` stores a ticket (ID, topic, account, time, status) and emails it to the
  owner's support address through a transactional email service; the user gets an automatic
  "we got it" email with the ticket ID. The owner replies from that mailbox. Message text is
  personal data: it is kept only in the ticket and the mailbox (deleted with the account),
  never logged (logs carry the ticket ID only).
- Spam / abuse: App Check in the app, a CAPTCHA (e.g. Cloudflare Turnstile) and a rate limit on
  the website form.
- A `support@<domain>` address (domain email forwarding, e.g. Cloudflare Email Routing, free)
  forwards to the owner's inbox; the same address is the DPDP grievance contact and the Play
  listing's contact email.

### 6. "Support the app" (donations)
- **In the app only**: a Play Billing consumable ("Buy us a coffee", a few fixed amounts). It
  unlocks nothing and goes to the free pool's revenue like any sale. Play's payments policy
  treats tips to the developer as an in-app payment; only donations to registered charities are
  exempt. Verify the current policy before launch.
- **No payment page on the website** for now (it would mean handling payments and refunds
  ourselves, §3). The app never links out to pay outside Play (Play's anti-steering rule).

### 7. Knowing our users: a short first-run survey
After sign-in, once, on one screen, every question optional with a visible **Skip**:
1. **Where did you hear about CopyCut?** Instagram, YouTube, a friend, Play Store search,
   Google search, ChatGPT / Claude / another AI assistant, our blog, other (free text).
2. **What describes you best?** Content creator, traveller, small business / shop, student,
   event or wedding videos, just for fun, other.
3. **What do you mostly make?** Travel, family and friends, food, fitness, business promos,
   events, other (multi-select).
4. **Your editing experience?** Never edited, basic phone edits, I use an editing app
   regularly, professional.
5. **Which apps do you use today?** CapCut, InShot, VN, Instagram's editor, other
   (multi-select).

Age is not a survey question: the DPDP age check (under-18 parental consent) is a separate,
required sign-up step. Answers are stored with the account (deleted with it), used only in
aggregate to decide marketing and which templates to make (the purpose shown on the screen),
never sold or shared. **Install source without asking:** the Play Install Referrer API plus
UTM-tagged links on the website and social posts show which channel brought each install.

### 8. Measured cost per Reel
To be filled from a timed analyzer run on the reference Reels (wall time per stage, peak memory)
and converted to an L4 estimate; then re-measured on the deployed worker, which is the number
the price uses.

| Reel | Length | Analyzer time (measured) | GPU-time cost at ~$0.67/h L4 |
|---|---|---|---|
| _pending_ | | | |

Cloud Run L4: billed per second, about $0.67/hour without zonal redundancy (third-party figure,
Nov 2026: check Google's price list), CPU and memory billed on top; no GPU free tier. A cold
start (loading ~3 GB of weights) is part of every job's billed time while instances scale to
zero; keeping one warm instance would turn this into a fixed monthly cost and is not done.

**Estimate until measured** (one 15-30 s Reel; worker: 1 L4, 4 vCPU, 16 GiB; Cloud Run
CPU/memory rates approximate, from memory: check the price list):

| Part | Low (3 min) | High (10 min) |
|---|---|---|
| GPU, L4 at ~$0.67/h | $0.034 | $0.112 |
| CPU + memory (~$0.000018/vCPU-s, ~$0.000002/GiB-s) | $0.019 | $0.062 |
| Upload storage, transfer, queue, push (seconds, a few MB) | < $0.005 | < $0.005 |
| **Per Reel** | **≈ $0.06 (₹5)** | **≈ $0.18 (₹15)** |
| + ~25% for failed / retried / refunded jobs | ≈ ₹6 | ≈ ₹19 |

Worked price example (not a decision): a ₹49 credit, GST-inclusive → ₹41.5 after 18% GST →
≈ ₹35 after a 15% store fee → ≈ ₹16-29 left after cloud cost. Fixed costs are separate and
kept near zero (§1a): scale-to-zero API, the database choice still open, domain, email service.

## Consequences
- The free app stays near-zero cost per user; paid compute is paid for by its user before it
  runs, and free compute only from earned revenue (§1a). The owner never funds GPU time.
- No free custom templates at launch until the first revenue arrives; the "3 free" offer is
  a promise the pool keeps, not a fixed one.
- New server parts: purchase verification and refunds (Play Developer API, real-time developer
  notifications via Pub/Sub, Voided Purchases API), the credit ledger and free pool, the CPU
  pre-check, a job queue, the GPU worker image, push notifications, per-user private templates.
  Each new dependency (Play Developer API client, FCM) needs approval in `guardrails.toml` when
  its step starts.
- Auto-made templates skip our human review (§5.1 step 10). They are private, carry their
  warnings, and a poor result is refunded; they never join the public catalogue unless we
  review and publish them ourselves.
- Copyright: the user confirms they may use the Reel; nothing of the creator's content is kept
  or shared (root CLAUDE.md §11).
- Store fee + GST make the price several times the raw GPU cost; the ADR's numbers decide it.
- A refunded or charged-back purchase (Play notifications / Voided Purchases API) takes its
  unused credits back automatically (§3).
- **A spending cap**: a Google Cloud budget alert and a maximum number of GPU worker instances,
  so a bug or an attack cannot run up an unbounded GPU bill.

## Before launch (outside this repo; verify each against the current rules)
- **Website pages** (required by Play): privacy policy, terms of service, refund and
  cancellation policy, contact / support, account and data deletion (Play needs a web link for
  it), "about".
- **Payments as an individual**: Play Console personal payments profile and bank account;
  whether Play shows your address publicly once the app sells; GST registration and income tax
  on Play payouts (ask a chartered accountant).
- **Play Console**: a new personal developer account must run a closed test with a minimum
  number of testers for a minimum number of days before production; the Data safety form ("no
  media collected" for the free path, ADR 0006; the custom-template upload declared); content
  rating; target API level.
- **DPDP Act**: consent notice, purpose limitation, grievance contact (§5), and an age check:
  parental consent for users under 18.
- **Copyright complaints**: a takedown address and process (same support form, topic
  "copyright"), and removal of a custom template on a valid complaint.

### Compliance documents (a lawyer reviews them before launch; this list is not legal advice)
| Document | Why it is needed |
|---|---|
| Privacy policy | Play (mandatory URL), DPDP Act 2023 + Rules (what, why, how long, rights, grievance) |
| Terms of use | Account rules, acceptable use, the user's licence to the app, limitation of liability, governing law (India) |
| Refund and cancellation policy | Consumer Protection (E-Commerce) Rules 2020 and Play's own refund rules; states the automatic rules of §3 (failed job → credit back; unused credit refundable within the stated days; pass cancelled in Play) |
| Delivery policy (digital) | Credits arrive at once; a template within the job's time limit; free templates only while the free pool has budget |
| Credits and donations terms | Credits are not money, no expiry or a stated one, not transferable; donations unlock nothing and are not refundable except by law |
| Content and copyright policy | The user may only upload Reels they have the right to use; custom templates are private; takedown process and repeat-infringer rule (IT Act 2000 / Intermediary Rules 2021 safe-harbour duties) |
| Music policy | Templates never ship the reference Reel's music; the user adds music they have the right to use (root CLAUDE.md §11) |
| Grievance officer notice | DPDP + IT Rules 2021 + E-Commerce Rules: name, contact; acknowledge within the legal time, resolve within the legal time |
| Children and age policy | DPDP: verifiable parental consent under 18; no tracking or targeted ads for children |
| Account and data deletion page | Play needs a web link; DPDP right to erasure; how to do it in the app and by email |
| Seller details page | E-Commerce Rules: your legal name as an individual seller, address, contact, GSTIN if registered, prices shown with taxes |
| Open-source licences screen | Model weights and libraries (Apache-2.0 / MIT notices: SAM 2.1, SigLIP 2, Florence-2, Media3, …) |
| Website cookie notice | Only if the website uses analytics or cookies beyond what's strictly needed |
| Play Data safety form | Must match the privacy policy exactly (custom-template upload, survey answers, support emails) |
