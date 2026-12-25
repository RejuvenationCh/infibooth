# Dropdown text placement repair

The installed 2.1.1 Capture screen at 1024x700 reproduces the user screenshot: Event, Frame and Capture mode text sits on each field bottom. style_spinner omitted vertical alignment and sizing, while individual callers bound competing full-height text boxes.

Keep column geometry and data behavior. Centralize left alignment, vertical centering, horizontal padding, single-line ellipsis and resize-aware text_size in style_spinner. Remove caller sizing overrides in Capture, Sessions and Camera; retain Camera font choice. Check the existing editor source selector too.

Write failing checks against actual CoreLabel rendered glyph positions; verify resize, text changes and existing selector callbacks. Run supported density checks, full suite and native source screenshots. Independently review, build 2.1.2 and verify installed real Capture at the observed 1024x700 window with dropdown interaction. Preserve production files and keep prior app backup.

A second reproduced defect: generic rectangle-size bindings expanded the one-pixel job/session rules to full panel height. Preserve fixed divider height while leaving background rectangle sizing unchanged. Both supported sizes now have explicit divider bounds checks.
