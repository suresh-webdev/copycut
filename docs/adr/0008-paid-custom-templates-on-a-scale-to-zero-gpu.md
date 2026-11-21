# ADR 0008 — Free built-in templates; paid custom templates on a scale-to-zero GPU

**Status:** proposed · 2026-11-19 (direction set by the product owner: "~50 templates free; a
user who wants their own Reel turned into a template pays what the cloud costs; Google Play
billing, Razorpay too if the user prefers; Android first")

## Context
ADR 0006 puts everything a user does with their own videos on the phone, so a free user costs
almost nothing. The one job that cannot run on the phone is the analyzer (`studio/analyzer`):
a Reel → template needs SAM 2.1, Florence-2, SigLIP 2 and shot detection, gigabytes of
weights and minutes of GPU time. Today templates are made only by us. Users want templates from
Reels they like, and the product owner wants that to pay for itself.

## Decision

### 1. What is free and what is paid
- **Free:** the built-in catalogue (target ~50 templates, made and checked by us, ADR 0006) and
  everything the phone does with them: matching, grading, preview, render, export.
- **Paid:** "make a template from my Reel": one credit per Reel. The template is private to
  the user who made it.
- **Android first.** Google Play developer account: one-time $25. Apple's developer programme
  ($99 a year, about ₹8,300) and an iOS app come later, as a separate decision.

### 2. Price: a fixed credit, not a metered bill
Play products have fixed prices and users dislike variable ones. A credit's price covers:
measured cloud cost per Reel (§8) + failed jobs and refunds + the store fee + 18% GST + margin.
The price is set in config, never in code; it is revisited when §8 is measured again.

### 3. Payment
- **Google Play Billing** (required for digital goods in a Play app): a consumable in-app
  product per credit (or credit pack). Inside Play's own sheet the user can already pay with
  UPI / Google Pay, cards, Play balance or carrier billing; this is how games such as Shadow
  Fight take Google Pay.
- **Razorpay as the alternative** through Google Play's *user choice billing* for India: the
  user picks Play or Razorpay on a choice screen; Google's fee is reduced by about 4 points, not
  removed. Terms are under regulatory review: verify the current programme, enrolment and fee
  before launch.
- **The server grants credits only after verifying the purchase** (Play Developer API purchase
  token, or Razorpay's signed webhook), once per purchase (idempotent), and records it in an
  audit log (IDs and amounts only).

### 4. The job ("query → response")
1. `POST /v1/custom-templates` with a verified credit → the API checks the upload's container,
   codec, size and duration with `copycut_media.probe` (limits in config: e.g. ≤ 90 s, ≤ 1080p
   proxy made on the phone), reserves the credit, and returns a job ID and a signed upload URL
   (≤ 15 min).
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
- **In the app**: a Play Billing consumable ("Buy us a coffee", a few fixed amounts), through
  the same choice screen as credits (Play or Razorpay). It unlocks nothing. Play's payments
  policy treats tips to the developer as an in-app payment; only donations to registered
  charities are exempt. Verify the current policy before launch.
- **On the website**: a Razorpay payment page / UPI link (outside the app, no store fee).
- The app never links out to the website's payment page to avoid Play Billing (Play's
  anti-steering rule); the choice screen of §3 is the only alternative.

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
≈ ₹35 after a 15% store fee → ≈ ₹16-29 left after cloud cost. Fixed costs are separate: the
always-on API + Postgres (small instances), domain, email service; they don't scale per Reel.

## Consequences
- The free app stays near-zero cost per user; the only paid compute is paid for by its user.
- New server parts: purchase verification (Play + Razorpay), a job queue, the GPU worker image,
  push notifications, per-user private templates. Each new dependency (Play Developer API
  client, Razorpay SDK, FCM) needs approval in `guardrails.toml` when its step starts.
- Auto-made templates skip our human review (§5.1 step 10). They are private, carry their
  warnings, and a poor result is refunded; they never join the public catalogue unless we
  review and publish them ourselves.
- Copyright: the user confirms they may use the Reel; nothing of the creator's content is kept
  or shared (root CLAUDE.md §11).
- Store fee + GST make the price several times the raw GPU cost; the ADR's numbers decide it.
- A refunded or charged-back purchase (Play voided-purchases API, Razorpay refund webhook)
  takes its unused credits back.
- **A spending cap**: a Google Cloud budget alert and a maximum number of GPU worker instances,
  so a bug or an attack cannot run up an unbounded GPU bill.

## Before launch (outside this repo; verify each against the current rules)
- **Website pages** (also required by Razorpay's account approval and by Play): privacy
  policy, terms of service, refund and cancellation policy, contact / support, account and data
  deletion (Play needs a web link for it), "about".
- **Business and payments**: Play Console payments profile and bank account; Razorpay KYC (PAN,
  bank, business details); whether GST registration is needed for this turnover and who remits
  GST on Play sales (ask a chartered accountant).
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
| Privacy policy | Play (mandatory URL), DPDP Act 2023 + Rules (what, why, how long, rights, grievance), Razorpay approval |
| Terms of use | Account rules, acceptable use, the user's licence to the app, limitation of liability, governing law (India) |
| Refund and cancellation policy | Consumer Protection (E-Commerce) Rules 2020, Razorpay approval, Play's own refund rules for Play purchases; failed jobs refunded automatically (§4) |
| Delivery policy (digital) | Razorpay asks for "shipping / delivery": credits arrive at once; a template within the job's time limit |
| Credits and donations terms | Credits are not money, no expiry or a stated one, not transferable; donations unlock nothing and are not refundable except by law |
| Content and copyright policy | The user may only upload Reels they have the right to use; custom templates are private; takedown process and repeat-infringer rule (IT Act 2000 / Intermediary Rules 2021 safe-harbour duties) |
| Music policy | Templates never ship the reference Reel's music; the user adds music they have the right to use (root CLAUDE.md §11) |
| Grievance officer notice | DPDP + IT Rules 2021 + E-Commerce Rules: name, contact; acknowledge within the legal time, resolve within the legal time |
| Children and age policy | DPDP: verifiable parental consent under 18; no tracking or targeted ads for children |
| Account and data deletion page | Play needs a web link; DPDP right to erasure; how to do it in the app and by email |
| Seller details page | E-Commerce Rules: legal name, address, contact, GSTIN if registered, prices shown with taxes |
| Open-source licences screen | Model weights and libraries (Apache-2.0 / MIT notices: SAM 2.1, SigLIP 2, Florence-2, Media3, …) |
| Website cookie notice | Only if the website uses analytics or cookies beyond what's strictly needed |
| Play Data safety form | Must match the privacy policy exactly (custom-template upload, survey answers, support emails) |
