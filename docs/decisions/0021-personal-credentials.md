# 0021 - It runs as a person, so it behaves like one

**2026-12-06**

## Context

Asked whether netmapper runs under a read-only service account or personal
credentials, because 150 read-only logins from one host inside two minutes looks
like reconnaissance to a SIEM and the company has a SOC, the user answered: "I'd
let it run under my user."

Two things follow, and the second one is unwelcome.

## Decision

**Pacing is the default, speed is opt-in.** Concurrency defaults to 4, not the
10 to 20 the first implementation used, and a run can be slowed deliberately. A
sweep that takes four minutes instead of forty seconds costs nothing worth
having and does not look like a sweep. Every run records who ran it and when, so
"was that you at 14:12?" has an answer.

**There is no unattended run.** The password is never written to disk, so a
scheduled job would need it stored, and a personal credential in a cron job is
the wrong thing to build whatever the policy says. netmapper is started by a
person, every time.

## Consequences

Drift (0014) compares against netmapper's own previous run, and nothing will
produce that run unless someone does. So drift is worth what the habit of
running it is worth - a plan generated before an audit gives a picture and no
history. If regular unattended runs ever matter, the thing to ask for is a
read-only service account, and this record is the argument for it.
