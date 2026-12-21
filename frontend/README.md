# LIMS 17025 frontend — v1.0.0

React + TypeScript + Vite web client for the independent semiconductor testing laboratory LIMS. The canonical release version is defined in the repository-root `VERSION` file; the frontend package and lockfile are synchronized to that release.

Start the full stack from the repository root with `docker compose up --build`; open http://localhost:5173. API docs are available at http://localhost:8000/docs.

For local development, run `npm install && npm run dev` in this directory. Set `VITE_API_BASE` if the API is hosted on another origin. `npm test` runs the frontend unit tests and `npm run build` performs a TypeScript check and production build.

The UI provides laboratory operational overview and workspaces for core sample, task, equipment, report, quality, semiconductor and optocoupler workflows. Some specialized administrative or lifecycle operations remain API-first and may require authorized use of the OpenAPI interface; the presence of a backend workflow does not imply every action is exposed as a frontend control.

## Release and validation boundary

v1.0.0 is a formal software release. It does not mean production deployment is complete or ISO/IEC 17025 intended-use validation is complete. Actual laboratory methods, equipment calibration, personnel competence and authorization, training, quality-manager approval, real-sample field acceptance and production security configuration remain laboratory responsibilities.

Automated acceptance uses synthetic data only. Validate security, usability, integration, report output and intended use in the target laboratory environment before relying on the software for controlled laboratory records. This release is not ISO/IEC 17025 conformity certification or CNAS accreditation.
