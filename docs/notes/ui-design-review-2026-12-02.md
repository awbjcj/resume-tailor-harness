# Web interface review · December 2, 2026

The review covered 41 route views, including the profile’s skills tab, in a local production build of Résumé Tailor Harness. The route sweep used realistic API fixtures at 320, 375, 768, 1024, and 1440 CSS pixels. It checked document width, controls clipped by a parent, page exceptions, and route titles. The workflow tests exercised populated, loading, error, and editing states separately.

## Findings and changes

| Surface | Finding | Change |
| --- | --- | --- |
| Setup | At 320px the Documents and Search cards clipped “Skip for now” even though the page itself fit the viewport. | Card footers wrap their actions. The setup header uses less vertical space and the current step has a filled background. |
| Navigation | The mobile drawer hid its close button and stayed over the destination after a route change. Sidebar section labels were difficult to read. | The drawer has a visible close control. Selecting a destination dismisses it and focuses the main content. Dismissing it directly returns focus to the trigger. Both navigation layouts have a named landmark. |
| Dashboard | A zero count was very faint. At narrow widths, the stage connectors pushed counts and labels into uneven rows. | Queue links lead with their action and show a directional cue. Stages use aligned columns, readable zero counts, and wrapping labels. Application review decisions now give visible confirmation. |
| Job details | Previous and next controls sat over the content. Document-level arrow shortcuts could also respond while the user interacted with a tab or another dialog. | The job status, navigation, and close control share a toolbar. On short screens the masthead, tabs, and detail scroll together below it. Keyboard navigation stays within its owning dialog. |
| Gmail drafts and settings | Draft approval used a browser confirmation. Long draft text and the copy/save actions had little room on a phone. | The draft preview wraps long text and actions. The approval dialog presents the provider’s message, focuses Cancel first, and returns focus to Save. Only “Allow once” continues the challenged write. Gmail connection controls adapt to the width of the settings panel. |
| Guided workspaces and voice | The recording timer announced every second and advertised a 120-second limit despite a 110-second cutoff. Pressing Enter during text composition could submit a partial reply. | The timer displays the actual cutoff. Recording start is announced separately from elapsed time. The composer shows keyboard focus around the input and respects input-method composition. |
| Account, administration, and analytics | The light account description measured 4.35:1 on its tinted surface. A dark destructive control measured 4.39:1. Narrow member tables required horizontal scrolling without a keyboard target. | The theme uses stronger muted and destructive text colors. The scrolling regions for member, quota, and cohort tables have accessible names and keyboard focus. |
| Shared components, roadmaps, and motion | Card actions used viewport width even inside a narrow panel. Several loading icons and skeletons continued moving with reduced motion enabled. | Card actions respond to card width. Dialog titles reserve room for Close, and long confirmations fit a scrollable viewport. Reduced motion stops continuous loading animations. Roadmap detail changes fade in and links give brief directional feedback. |

## Coverage

| Area | Screens and interactions |
| --- | --- |
| Account access and setup | Sign-in, registration, verification, password recovery, profile completion, and all five setup steps |
| Daily job search | Dashboard, Scout, Triage, Shortlist, Pipeline, discovery actions, application review, job detail tabs, and job documents |
| Preparation | Profile materials and skills, Coach, Interview, Career Lab, match gaps, and the roadmap library and detail view |
| Tracking and analysis | Applications, comparison views, analytics, queue stages, and run history |
| Configuration | All 12 settings destinations, including email, mailboxes, models, reviewer configuration, and application profile disclosures |
| Governance | Account, billing, workspace members, quotas, provider routing, and confirmation dialogs |

## Verification

- All 205 route-and-width checks passed for page overflow, clipping in the checked elements, and uncaught browser exceptions. The desktop and mobile dashboard comparisons used the same data before and after.
- All 41 views passed the automated axe checks in English with the light theme at 768px and in Chinese with the dark theme at 375px. The baseline had contrast and keyboard-scrolling findings on Account, Admin, and Admin Quotas.
- All 322 fixture-backed browser scenarios passed across the full run and targeted reruns. Keyboard checks included dismissing the navigation drawer, cancelling and approving a Gmail draft, composing an interview answer, and reaching setup actions at 320px. At 844 × 390, the job dialog kept Close in view while a résumé action was scrolled into view and activated.
- All 1,206 frontend unit tests, lint, the translation catalog check, and the production build passed. Initial JavaScript measured 264,814 bytes gzipped against the project's 200,000-byte target and passed its 265,000-byte regression ceiling.

Manual screen-reader speech and live Gmail consent, transcription billing, and payment processing were outside the local fixture checks.
