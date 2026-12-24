# Harborlight Mobile QA — free, on demand only

## Run
GitHub Actions > Harborlight on-demand mobile audit > Run workflow. Select all, Apple or Samsung; optional model substring. The workflow must exist on main before GitHub enables manual dispatch. The browser suite runs each named profile in portrait and landscape, against a disposable local deployment. It uploads viewport/full-page images, traces, logs, layout/touch measurements, axe accessibility findings and a coverage report. Use `python qa/run_mobile_audit.py --list` locally to see inventory. Install requirements, Playwright and Chromium/WebKit first; optionally set HL_AXE_SCRIPT to local axe.min.js. The focused browser regression is also manual only. Existing ordinary CI stays enabled.

GitHub Actions > Harborlight on-demand native mobile audit > Run workflow: uses Xcode simctl and Appium XCUITest for actual Mobile Safari in available iOS simulator types, and Android SDK / Appium UiAutomator2 for actual Chrome in generic Android virtual devices with selected profile dimensions. Missing iOS types/runtimes, failed provisioning and incomplete runs are explicitly reported. It does not install every historical iOS version or simulate One UI. The two full audit workflows require no cloud test subscription. Standard GitHub-hosted runners are free for public repositories; review pricing if changing repository visibility or runner sizes.

## Physical Samsung test lab
Use https://developer.samsung.com/remote-test-lab with a free Samsung developer account. Reserve available physical devices. Samsung official skins (https://developer.samsung.com/galaxy-emulator-skin/galaxy-s.html) are cosmetic and do not include One UI; do not report a skinned emulator as physical hardware. Where the lab permits adb connectivity, run the native script locally using the lab's documented connection procedure and an isolated development server:
`python qa/native_mobile_audit.py --mode samsung_physical --model "Galaxy S26 Ultra" --udid DEVICE_SERIAL`.
Install Appium, UiAutomator2 and Appium-Python-Client before running. It verifies Samsung manufacturer and non-emulator status and records the actual device model; compare that model to the requested one manually before counting coverage. If lab networking/adb or browser automation is unavailable, perform manual testing in the lab with fictional accounts on a dedicated staging instance, save native screenshots, and mark it manual. Never send production credentials or real pantry records to the device lab. Lab reservations and available devices require account access and are not automated here.

## Scope and gaps
The versioned inventory covers iPhone 11 onward, relevant SE/mini/Plus/Pro/Max/e/Air/Duo display modes, Galaxy S20–S26 standard/Plus/Ultra/FE/Edge, and representative iPads and Galaxy Tab models. Samsung skipped S11. CSS profile values are reference estimates; display scaling, browser chrome, hardware, OS, accessibility settings, fold state and keyboard behavior vary. Some model rows are provisional/approximate and cannot be certified without native measurements. Current registry is not a promise of every tablet SKU or historic OS. Update on new releases using vendor specifications.
The browser suite checks public login/registration navigation, intake and donation modal navigation, inventory and donor controls, households, distribution, volunteers, reports, contacts, settings and sign-out. It captures page errors, 5xx API failures, horizontal overflow, small controls and axe violations. Native suite checks similar core navigation and captures actual browser UI/keyboard snapshots. Neither suite yet covers every mutation, every permission role, camera/QR permissions, offline network failures, all browser versions, manual older-user acceptance or performance under load. An audit must label these untested, not passed. The original fulfillment and offline regression tests remain separate. No paid accounts provisioned.

Sources:
- https://support.apple.com/en-us/108044
- https://developer.apple.com/documentation/safari-developer-tools/adding-additional-simulators
- https://developer.samsung.com/galaxy-emulator-skin/guide.html
- https://developer.samsung.com/remote-test-lab
- https://docs.github.com/en/actions/reference/runners/github-hosted-runners
- https://playwright.dev/docs/emulation
- https://appium.github.io/appium-xcuitest-driver/latest/guides/capability-sets/
