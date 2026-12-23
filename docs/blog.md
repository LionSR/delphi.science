# Editorial rules for the blog

Each issue tells one story about AI in research to a reader who is not in the field.

1. **One question.** Every card answers the question the card before it raises. A finding that does not fit goes to another issue.
2. **A short title, then the finding.** The title names the subject in at most eight words. The line under it states the finding, and someone outside the field can repeat it after reading it once. The title of a card says what its picture shows, in words that make sense when the card is shared alone: no “it”, “both” or “them” that points to another card.
3. **Every card is a picture.** A card has one picture, a title, and at most 45 words. Every mark in the picture stands for something counted: a paper, a page, a day, a share. An issue made of quotes may draw the scene of each quote instead. No decoration, and no axis or label that a phone cannot show.
4. **Every number can be recounted.** A method of at most 80 words says what was counted, until when and what is missing. A share from a small count shows its 95% interval. A difference or a trend is stated only if it is larger than chance, and only after checking that it holds inside each field and each part of the year. A field that the index covers badly gets no percentage.
5. **Claims stop at the evidence.** Two things that happen together are not called cause and effect. What authors say they did is reported as what they say. A guess is called a guess.
6. **Sources are primary and credible, and quotes are exact.** Someone opens every source on the day of publication. A result is news when its field’s experts or independent checks support it. A new preprint that nobody has checked gets no card.
   A card that relies on a work by someone else names it in a numbered note under its text: authors, journal or address, and year or date, on one line, with a link. The numbers run through the issue. Our own counts are explained in the method and get no note.
7. **People.** A single work is named only if it changed its field. No issue is built on the mistakes of one author. Labs are compared by what people use them for, with the same counting for each.
8. **No filler.** A card gives facts. What the numbers cannot show goes in the method, unless it is the story. Sentences such as “we cannot tell” or “it may still be right” are cut.
9. **AI use is stated** on every issue: what a model did, and who checked it.
10. **Dates are real.** An issue about an earlier period gives that period and the day it was published. A correction is added to the issue with its date, and the old number stays readable.

Before publication: run `npm run blog-cards` in `site/` with the site running, which saves every card as a picture for social media and the link previews. Recount the numbers, have a second model look for unclear or mannered sentences and, in a separate pass over the whole issue, for cards that do not follow from the one before, look at every card on a phone, and have a person approve the issue.

Issues are numbered like a journal, one volume a year. Every issue has its own look, set in `site/app/blog/covers.tsx`: its letters and its colours. Every card carries Delphi's mark, which `Issue` adds in the colour of the card's text ([design system](design-system.md)). Every card has the same shape, and its picture and at most 45 words fit in it. Each card is a page, and the pages run on through the volume, so a published issue never gains or loses a card. Pictures are drawn as they scroll into view, and stay still for readers who have turned motion off. The text is in `site/lib/blog.ts`, and the pictures are in `site/app/blog/pictures.tsx`.
