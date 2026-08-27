# Tester quickstart (first 10 minutes)

This gets you from zero to using Capo on a live engagement. Follow it once and you
are productive. Hitting a snag? See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## 1. Sign in

You need an account. It gets created one of two ways:

- **The instance admin (root) created one for you** from the host and handed you a
  password or a sign-in link. This works with no email setup.
- **You self-register** at `/register` and confirm by email. This only works if the
  instance has SMTP configured and your email is on the registration allowlist.

Open the app (in local development, `http://localhost:5173`), enter your email and
password, and select **Sign in**. If you forgot your password, use **Forgot password?**
on the sign-in page (needs SMTP), or ask root to send you a reset link.

**Role note.** To *create* engagements you must be **lead**, **admin**, or **root**. A
**consultant** works items on engagements they are added to. If you cannot create an
engagement, ask root or an admin to set your role or add you to one.

## 2. Create an engagement

On the **Engagements** page, use the **New engagement** panel. Enter a **Client name**,
pick a **Type**, and select **Create**. You land on that engagement's coverage board.

## 3. Bootstrap coverage

A new engagement's board is empty. Pick a methodology from the dropdown (for example
**OWASP Web Security Testing Guide v4.2**) and select **Bootstrap coverage**. Capo
creates one card per test case, grouped by category. That is your coverage board.

## 4. Work an item

Each card is one test case. On a card you can:

- **Claim** it. Select **Claim** and the card reads "Assigned to you". **Unclaim** to
  release it. This is how the crew divides work without stepping on each other.
- **Set status** with the dropdown (Not started, In progress, Completed, Blocked, N/A).
- **Mark it Pwned** by ticking the **Pwned** checkbox on a confirmed finding (it shows a
  flame). Pwned means "confirmed and chainable", separate from status.

## 5. Walk a chain

When you mark a card **Pwned**, a **Chain suggestions** section appears on it, listing
the test cases that finding can lead to next. Each suggestion shows the target, a
one-line **Rationale** for that specific hop, and a **Go to** button.

Select **Go to** to jump to the target's card. Work it, and if it is also Pwned, follow
its own suggestions. Each hop moves between single cards, so you can walk a chain to any
depth. A test case reached from several sources is still one card with one state.

## 6. Add notes

Select **Details** on a card to add notes. If the notes policy is on (the default), you
accept a one-time reminder first.

> Never put sensitive data in notes. No real credentials, tokens, session identifiers,
> personal data, customer records, or anything else extracted from a target.

Write your note and select **Save notes**.

## 7. Watch it live

The board updates in real time. When a teammate claims an item, changes a status, or
marks a finding Pwned, you see it without refreshing. The **Live** indicator at the top
right shows the connection state. The summary panel shows completion across the
methodology.

That is the core loop. Claim, test, set status, mark the wins Pwned, and follow the
chains they open up.
