# Changelog

## 0.1.11
- Fixed ingress/web-ui route handling for nested paths (`/water/...`) so links and license actions do not 404.
- Added route aliases for sensors/config/help/health and all license endpoints under both root and `/water` paths.
- Improved license UX:
  - Shows trial days left on the dashboard.
  - Surfaces activation errors in `Last error` when activation fails.
- Aligned instance fingerprinting with shared WA license backend behavior (HA core UUID based), enabling cross-addon key usage on the same HA instance.
- Removed hardcoded default meter from add-on defaults.
- Added branded water-themed icon/logo assets.

## 0.1.10
- Added ingress panel route support and updates to licensing UI text.

## 0.1.9
- Ingress-safe relative links/forms and redirect improvements.

## 0.1.8
- Web UI link path fixes for ingress deployment.

## 0.1.7
- Clarified independent Ontec licensing flow with cross-addon key compatibility.

## 0.1.6
- Removed legacy external dashboard dependency and moved 1/15/60 minute usage windows fully into add-on entities.

## 0.1.5
- Added Ontec licensing parity features: trial/order/activate/release in UI and API.

## 0.1.4
- Added Energy Dashboard-compatible entities for total water, flow, price, and total cost.

## 0.1.3
- Added stand-size sewer fixed-cost model and VAT roll-up updates.

## 0.1.2
- Added Ontec-only configurable tariff model and renamed MTD display to Ontec Meter.

## 0.1.1
- Added sensor catalog and improved add-on UI documentation.

## 0.1.0
- Initial public release.
