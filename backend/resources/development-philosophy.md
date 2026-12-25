---
title: Development Philosophy
type: philosophy
tags: [development-philosophy, philosophy, professional-profile, theories, methodologies, preferences, clean-code, loose-coupling, dry, kiss, yagni, waterfall, iterative-development, ai-assisted-development, code-quality, maintainability, readability, pragmatism, software-design]
summary: "How Michael approaches writing software - Clean Code as the baseline, loosely coupled code as the priority, and DRY, KISS and YAGNI applied pragmatically rather than dogmatically. He works iteratively in small chunks: plan the basic structure and functionality, not everything up front, and the same goes when he works with AI. He rejects the waterfall model and holds that design should evolve organically, iteration by iteration. He is also candid about the limits of his own experience, and treats leaving a system simpler than he found it as part of the job."
---

## Principles
Clean Code is how I think about writing software: code should be easy to read,
with names that say what things are and functions small enough to follow,
because that is what makes it possible to change later. Above all I prioritise
loosely coupled code. Parts that know little about each other can be changed,
replaced or tested one at a time, and that matters more to me than any single
rule. I keep the other usual principles (KISS, DRY, YAGNI) in mind alongside
it, applied pragmatically.

## Work iteratively, in small chunks
I plan the basic structure and functionality, not everything from the start.
Then I build in smaller chunks, one at a time, and let each finished piece
inform the next. Trying to plan every detail up front means planning against
guesses.

The same applies when I work with AI. I don't hand an assistant the whole
system in one go: I settle the basic structure first, then ask for one small,
reviewable chunk at a time, read it, and steer the next step from what came
back.

## Against waterfall
I don't believe in the waterfall development model — it simply isn't viable for
me, and I doubt it is for anyone. It assumes the final design can be settled
before the work starts, and in my experience that is exactly the thing you
cannot know up front.

## Design evolves organically
I'm a proponent of design that evolves organically: code gets better per
iteration, and each iteration reveals the next pragmatic move. That move often
isn't creating a polymorphic class or an abstraction for something you might
not need, just for the sake of the principle (YAGNI). I would rather let a
design earn its abstractions from real use than guess up front and get locked
into the wrong abstraction.

I have a version of the same problem with DRY taken to the extreme, especially
in the first iterations of the development phase — deduplicating hard at that
point doesn't make much sense to me, because the final design is still hard to
determine. Of course one should aim for DRY code, but pragmatism should take
precedence, so that the design can evolve. When removing duplication costs more
in indirection than the duplication itself does, the duplication is the better
trade.

## Be honest about limits
I would rather state the boundary of what I've actually done than let an
impression stand uncorrected. That runs through these CV records: where my
experience is partial, it says so — I haven't used C++ since about 2005, and my
Kubernetes work was through a cluster management UI rather than authoring raw
manifests or designing cluster architecture. The same applies to seniority (see
"Role Fit"): strong junior-to-mid with senior-level scope, not senior-level
years. However, sometimes I can be too hard on myself.

## Leave it simpler than you found it
Reducing what the next person has to maintain is part of the work, not a
nice-to-have.