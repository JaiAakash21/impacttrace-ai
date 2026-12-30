# ImpactTrace AI · Finding screen

This review build uses React, TypeScript and Tailwind CSS. It contains only the Finding screen. Run these commands in this directory with Node.js 24 and npm.

```sh
npm ci
npm run dev
```

Use `npm run build` to type-check and compile the production bundle. Use `npm run preview` to serve the compiled bundle locally.

## What the demo does

- Inspect each trace step by request, response or code line. The initial view opens on the first difference.
- Review the suggested change in a dialog. The demo never applies the patch.
- Replay repeats the synthetic result. Mark as intended records an owner, reason and expiry in session storage for the current tab. Close the tab and open the URL in a fresh tab to start over.
- The repository, PR, approver, trace, code and proposal illustrate a synthetic checkout. The example supplies no order or charge counts, so rule 3 is marked untested.

## Integration boundary

The adapter in `src/finding.ts` supplies fixture data. A future adapter will translate the runs API into this view and obtain waiver authorization from the server. There are no network calls to GitHub, agents or a rule evaluator in this build.

For review, check the merge verdict and next action at 1440px and 390px. Use Tab, Shift+Tab, Enter and Escape to inspect evidence, close the fix dialog and check waiver validation. The remaining five screens await feedback.
