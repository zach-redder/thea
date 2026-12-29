# 0038: Reading the page that's open

**Status:** accepted (0.19.0). Extends 0037.

## Context

To help with a task she has to know what's in front of Zach. A picture of the window shows one screenful, small, and costs more than text. The
extension already sits in the browser. Zach decided that addresses, titles and page text may all go to Claude.

## Decision

1. **The agent asks, the extension answers.** Nothing of a page is sent by itself. It's asked when Zach asks about a page (`page_read`), and
   while a focus session is on and he stays on one ("sees what I'm doing" switches that off).
2. **Only the page in front**, in a normal window.
3. **Not everything is hers.** The extension keeps back pages with a password field. The agent drops banking, paying, health and sign-in
   pages by address and title before any model sees them (`focus/relevance.py`, `may_read`).
4. **It's outside text**: fenced for the model, and what she does after reading it is treated with the same care as after a web page.
5. **Nothing of it is kept.**

## Consequences

- The extension now needs access to all sites, and the browser says so when it's loaded.
- Which pages are private is a guess by name. One it doesn't know, without a password field, is read.
- Drawn documents (Google Docs, PDFs) give little or no text; there the picture has to do.
