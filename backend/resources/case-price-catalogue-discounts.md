---
title: "Case: Price Catalogue Discounts for XL-BYG and Davidsen"
type: case
tags: [price-catalogues, pricat, edi, business-documents, integrations, erp, aspect4, sql, databases, data-analysis, discounts, contribution-margin, product-groups, pricing, builders-merchants, xl-byg, davidsen, stark, vpn, ipsec, ftp, csv, data-sync, testing, root-cause-analysis, problem-solving, ai-assisted-development, solution-ownership, code-ownership, iedi]
summary: "Michael owns the price catalogue (PRICAT) flows at iEDI for three Danish builders' merchant chains: XL-BYG, Davidsen and STARK. Customers of XL-BYG and Davidsen had complained for years about the prices in their catalogues; nobody had pinned that on missing discount types until he started looking into it. Guided on which types were missing (such as contribution-margin and product-group discounts) and which fields each needs, he worked out with SQL where that data lives in the chains' ASPECT4 ERP databases and how each discount is calculated, and implemented them all, for Davidsen and for every XL-BYG department. AI wrote the checks that compared the calculated prices against real orders, also held in ASPECT4. Product data is synced weekly. INTERNAL: proprietary employer code and customer data, so there is no public repository to point a hiring manager at."
---

## What a price catalogue is
A price catalogue (PRICAT, in EDI terms) is the document that tells a trading
partner which products a supplier sells and at what price. If the price in the
catalogue is wrong, every order placed from it starts from the wrong number, so
the catalogue has to match what the customer will actually be charged.

## What he owns
Michael has code ownership of the price catalogue flows for three Danish
builders' merchant chains: XL-BYG, Davidsen and STARK, with product data synced
weekly. The chains deliver their data in two different ways:

- XL-BYG and Davidsen run the ASPECT4 ERP, which iEDI reads directly over an
  IPsec VPN connection.
- STARK delivers a CSV file per customer over FTP.

## What was wrong
Customers of XL-BYG and Davidsen had complained for years about the prices in
their catalogues. The complaints had never been traced to a cause: nobody had
identified that the flows were missing discount types the chains actually give.
He found that gap when he started looking into the flows.

## The work
He got guidance on which discount types were missing, such as
contribution-margin discounts and discounts on product groups, and on which
fields each one needs to be active and calculated. Turning that into working
discounts meant finding the data in ASPECT4, whose database spans a large number
of tables. He navigated those tables with SQL to work out where those fields
live and how each discount has to be calculated from them, per customer and per
department. He implemented the discounts for every XL-BYG department and for
Davidsen.

## Checking the prices
A discount that is calculated correctly in code can still be wrong against
reality, so the test that mattered was whether the calculated discount price
matched what had actually been charged. The chains' order data is also in
ASPECT4, so he had AI write the checks that compared the two, which turned a
slow, manual cross-check into a fast one.

## Outcome
Every missing discount type is now implemented for XL-BYG and Davidsen, ending
years of complaints from their customers about catalogue prices.

## Why this one is representative
The fix itself was careful data work, but the part that mattered most came
first: noticing that a long-running complaint had a cause nobody had named. It
is the same pattern as his other iEDI work (see "Case: Fixing and Simplifying
the Despatch Advice Flow"): owning a production integration end to end, and
getting to the right answer by reading the data that is actually there rather
than assuming it. It also shows how he likes to use AI (see "Development
Philosophy"): as a fast way to check work against real data, with him deciding
what is checked and what the result means.

## Status
Running in production at iEDI, and internal: proprietary employer code and
customer data, so there is no public repository, package, or URL a hiring
manager can inspect. For the role this sits inside, see "Software Developer @
iEDI".
