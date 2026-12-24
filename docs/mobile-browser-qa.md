# Mobile browser QA — on demand, free first

## Trigger policy
Run the focused mobile browser workflow only on explicit request using GitHub Actions > Harborlight focused browser regression > Run workflow (the workflow must first exist on the default branch). Do not schedule it or invoke it on pushes or pull requests. Ordinary CI and release safety checks remain unchanged.

## Current implementation
The existing workflow executes the full local application with fictional data, browser interactions, screenshots and Playwright traces on two representative emulated profiles. iPhone 11 uses WebKit and Galaxy S9+ uses Chromium; the latter is a legacy baseline, not a claim of Galaxy S20+ coverage. The focused workflow run 51543666927 succeeded before this trigger-only change. Full CI is separately failing and production deployment is blocked.

## Free-first expansion plan (not implemented or certified)
- Use standard GitHub-hosted runners while the repository is public (standard runner usage is free for public repositories). Review billing if visibility or runner type changes.
- Use Xcode's iOS/iPadOS Simulator and actual simulated Mobile Safari on macOS runners for available device types and OS runtimes; automate with Appium XCUITest when feasible. Discover and record installed devices/runtimes using simctl rather than claim absent devices were tested. Record actual simulator identity, OS, browser and screenshot.
- Use Android Studio/Android SDK emulator with Appium or Chrome automation for OS-level keyboard, orientation and browser behavior. Custom Galaxy viewport profiles are approximations, not Samsung firmware or physical devices.
- Use Samsung Remote Test Lab for actual available Galaxy devices, Chrome and Samsung Internet where available. A free Samsung developer account, reservation quotas and device availability apply. Do not assume unattended access or every historical model.
- Use Playwright full-application WebKit/Chromium profiles for remaining layout/interaction coverage. Custom profiles must use sourced viewport, pixel ratio and touch settings; record engine and version, and distinguish browser emulation from OS simulation.
- Target iPhone 11 onward and Galaxy S20 onward (Samsung did not release S11), including relevant mini/Plus/Pro/Max/Ultra/FE variants, and iPad and Galaxy Tab profiles. Maintain a versioned model inventory. Mark unavailable or not tested explicitly. Test portrait and landscape, keyboard/form behavior, navigation, errors, offline replay and backend persistence. Never use actual pantry records or production admin credentials.
- Evidence: commit, test date, device model, OS/browser version, execution mode (physical / OS simulator / browser emulation), viewport, screenshots, trace and assertions. Do not claim physical-device certification from an emulator. No paid services or subscriptions authorized.

References:
- https://developer.apple.com/documentation/safari-developer-tools/installing-xcode-and-simulators
- https://developer.apple.com/documentation/safari-developer-tools/adding-additional-simulators
- https://developer.samsung.com/remote-test-lab
- https://docs.github.com/en/actions/reference/runners/github-hosted-runners
- https://playwright.dev/docs/emulation
