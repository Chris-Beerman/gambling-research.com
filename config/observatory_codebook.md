# Media observatory codebook

Version 1. This file is the coding instruction given to the AI coder and to the
human coder alike. It is published with the method note.

The unit is one distinct story: a single piece of news, analysis or opinion,
counted once however many outlets carried it.

## 1. Scope

A story is IN SCOPE when it passes all three tests.

1. U.S. outlet. (Already true of everything you are shown.)
2. Editorial content: news, analysis or opinion written by a newsroom or a
   named contributor.
3. Main subject: sports betting or prediction markets appear in the headline or
   the first three paragraphs, and at least half of the story is about them.

A story is OUT of scope, with one of these reasons:

- `odds_picks`: its purpose is to tell readers what to bet on, or it lists
  lines, spreads, props or predictions for bettors.
- `promo_review`: it promotes a sign-up offer or bonus code, or reviews or ranks
  sportsbooks or betting apps.
- `press_release`: published by or for an operator, league or vendor, including
  newswire releases and operator blogs.
- `passing_mention`: betting appears only as a sponsor name, an odds line in a
  game story, a stock-market note, or a sentence or two.
- `non_us`: the story is only about betting in another country.
- `not_editorial`: a letter to the editor, a listing, a video page with no
  article, or other non-article content.
- `other_gambling`: about casinos, lotteries, iGaming, daily fantasy or
  sweepstakes apps, where sports betting or prediction markets do not meet the
  main-subject test.

Edge cases:

- A game story or athlete profile is in scope when a betting scandal, a
  betting-related threat to a player, or a betting rule is its main subject.
- Daily fantasy and sweepstakes apps are in scope only when the story treats
  them as sports betting.
- An opinion column is in scope.

## 2. Help code

Give exactly one code, the highest that applies in this order.

- `help_pointer`: the story's own text tells readers where or how to get help.
  Counts: a helpline name or number; how to find a Gamblers Anonymous meeting,
  treatment or counseling; how to self-exclude or set a limit; a link labeled
  as help; a help box the newsroom added to this story. A quoted source giving
  a helpline number counts. A named helpline without its number counts only if
  the name alone is enough to find it (1-800-GAMBLER does; "a state helpline"
  does not).
  Decision test: could a reader who wanted help act on this story alone,
  without searching elsewhere?
- `mention_only`: a help resource or tool is named, but readers are not
  directed to it. Examples: "the bill requires deposit limits"; "calls to the
  state helpline rose"; "he later entered treatment"; a link to an operator's
  responsible-gaming page. "Bet responsibly" with no resource is not a mention.
- `boilerplate_only`: the only help text sits outside the story: a site-wide
  footer, an operator's ad disclaimer, an affiliate disclosure block.
- `none`: no help resource appears anywhere.

## 3. Story type

One type, chosen by the main subject. If two fit, choose the one the headline
leads with.

- `industry`: revenue, handle, deals, launches, marketing, company news.
- `legal_regulatory`: bills, rules, enforcement, lawsuits, court rulings,
  integrity cases.
- `harm_focused`: addiction, debt, mental health, public health research,
  helpline data.
- `personal_story`: one person's or family's experience is the spine of the
  story.

## 4. Product

`sports_betting`, `prediction_markets`, or `both`. Code `both` only when each
gets substantial space.

## 5. Summary

One sentence, in your own words, saying what the story reports. Do not quote
the story.
