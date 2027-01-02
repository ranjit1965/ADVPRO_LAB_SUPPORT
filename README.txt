ASSETDESK v5.0 — Python backend + React app (Vite)

RUN (no Node.js needed: the React app is already built into static/)
1. Install Python 3.8 or newer (see requirements.txt).
2. Open a terminal in this folder and run:   python server.py
3. Your browser opens http://localhost:8000  (keep the terminal open; Ctrl+C stops it).
   Another port:  python server.py 9000

WORK ON THE REACT APP (needs Node.js 18 or newer)
   cd frontend
   npm install            (once)
   npm run dev            -> http://localhost:5173 with live reload; keep `python server.py` running for the API
   npm run build          -> rebuilds static/ so `python server.py` serves your changes on :8000
   npm run lint           -> checks the code

LOGIN (on MongoDB: the username and password of the Daily Entry Report app)
   AssetDesk reads the collection "users" in EMPLOYEE_DB: userId, passwordHash (bcrypt), name, role, active. It never writes there.
   Role LAB_SUPPORT    admin, but without the Employees page, and the Monthly Report shows only their own month (other roles: LOGIN_ADMIN_ROLES in .env / Vercel)
   Every other role    staff. To let only some roles in, set LOGIN_ROLES.
   Add, block (active: false) or reset a login in the Daily Entry app; AssetDesk follows within a minute.
   "python server.py" prints how many logins and admins it found. Check that line before you push to Vercel.
   Nobody can sign in? Set LOGIN_SOURCE=assetdesk (.env, or Vercel and redeploy): the old AssetDesk logins from before v4.5 work
   again until you remove it. They are still in the "users" collection of AssetDesk's own database.
   Without MongoDB there are two test accounts: admin / admin123 and staff / adv123.
   Staff:             no "Manage" section (Employees, Locations, Reports, Settings), cannot delete products.
                      When staff add a product it is sent to the admin as a request (Product Requests page);
                      the product is created only when an admin approves it. Admins add products directly.

SCREEN SIZES
   The layout follows the width of the window: over 1000 px the full menu, 701-1000 px (tablet or a smaller window)
   the icon menu, up to 700 px (phone) a menu button in the top bar. Wide lists slide sideways inside their own box.
   The rules are the last block of frontend/src/style.css.

TRASH (Assignments & Shifts > Trash tab)
   Drag products or the basket onto Trash to mark them dead (with a reason and date). The list shows how long
   each product lived, its purchase and repair cost and how much of its life it was in use. "Life report" prints
   one product's full lifetime report; "Report" prints all dead stock; "Excel" downloads it (.xlsx). Admins can restore.

Every assignment, shift, stock transaction, maintenance record and product added stores the name of
the user who made it, shown as "by ..." in the logs and in the reports.

DAILY ACTIVITY ENTRY (sidebar > Daily Entry, every login)
   Name, activity date (today or earlier) and Declare (None / Leave / Week off). Sixteen activity tabs: Class,
   Seminar / Work Shop, Marketing Support, Course Preparation, Self Learning / Knowledge Sharing, Faculty
   Development, Travelling Time, Others, Complaints, Raise Complaint, Troubleshooting, Tech Support, Repair,
   Lab Maintenance, Exam Admit, VPN Assign. Each entry has Time from / Time to (HH:MM; the next
   entry starts where the last one ended, day starts 09:00), Worked at (Center / College / Corporate / Work from
   home), worked hours, the tab's own fields and "Did you face any issue?". Overlapping slots are refused.
   Save (or Ctrl+S), Clear, Delete, Exit. "Entries for the day" lists the day: select a row, then Edit.
   "My entries" lists your days and hours. Staff enter only their own day; an admin can pick anyone.
   Admin edits the dropdown lists (colleges, depts, courses, issue names, Others headings ...) in
   Settings > Dropdown values. Reports > "Daily activity" lists every entry (Excel export with filters).
   Product dropdowns list the products of the chosen place: a location whose name has "Lab 1" in it ("Computer Lab 1") is
   Lab 1, and so on up to Lab 5; every other place is "Outside lab". A product that is not listed can be typed.
   + or Ctrl+A on Raise complaint location, Tech support place, Travel purpose and Exam type saves a new value for
   everyone (any login). Removing values: admin, in Settings. In text boxes Ctrl+A still selects all.
   Repair and Tech Support only record the work; they do not change a product's status or the stock.
   Saved in MongoDB collections "dailyEntries" and "dayStatus".

COMPLAINTS (sidebar > Complaints, every login)
   Choose the employee: their details fill the text box, then write the complaint. Lab members work on it in
   Daily Entry > Complaints (status and sort out date), which also updates the complaint. Only the creator or an admin
   edits it, only an admin deletes it. MongoDB collection "complaints". Entries of the old Create Complaint tab stay in the lists.

PENDING POPUP
   After each login: complaints that are not solved, and issues ("Did you face any issue?" = Yes, or a Raise Complaint without
   a solution). "Mark solved" takes an issue off the list.

EXAM STUDENTS (sidebar > Exam Students, every login)
   Lists from Daily Entry > Exam Admit, files uploaded here, and students typed here. Filter by date, month, year, exam type
   and person; View shows the sheet, Download gives the original file, "Download all / these records" one Excel file.
   Kept in MongoDB collection "exam_records" (or data/exams/, which is never pushed to GitHub). Login needed; only an admin deletes.
   Not part of Settings > Download Backup.

MONTHLY REPORT (sidebar > Monthly Report)
   Staff see their own month, an admin everyone. Excel has three sheets: Summary, Day wise hours, All entries.

EMPLOYEES (on MongoDB: always the people of the Daily Entry Report app, nothing to set up)
   Everybody active in the collection "users" of EMPLOYEE_DB: name, employeeId (or code), role, phone, email, branch. Both databases
   must be in the same Atlas cluster, and the user in MONGODB_URI must be able to read there. Changes made in the Daily Entry app appear
   within 5 minutes. AssetDesk never changes the people there. Only an employee's location is kept here; everything else is changed in the Daily
   Entry app. The names are the list in Complaints, Assignments, products and the faculty name in Daily Entry (Class, Seminar, Raise
   Complaint).
   If you change the Daily Entry app, keep the collection "users" and these field names, or sign-in and the lists stop:
   userId, passwordHash, name, role, active, employeeId, code, phone, email, branch.
   Never set MONGODB_URI to that database: AssetDesk rewrites its own collections.

LAB SUPPORT ENTRIES IN THE DAILY ENTRY APP
   Every Daily Entry of a LAB_SUPPORT person is also saved as a row in "daily_entries" of EMPLOYEE_DB, in the same moment. If that
   row cannot be written, nothing is saved. Editing or deleting the entry here does the same there. AssetDesk only touches its own rows:
   id "ADK-1", "ADK-2" ... and source "assetdesk". Change those entries in AssetDesk, not in the Daily Entry app. Leave / Week off is
   not sent. "biometric_days" is never touched. The user in MONGODB_URI needs readWrite on both databases.
   Row: id, facultyCode (code), facultyName, activityDate, facultyIn, timeFrom, timeTo, activityType, details {}, outstation, createdBy,
   createdAt, updatedAt, searchText, source. In details: the fields of the activity plus issueFaced, issueType, issueDetails.
   activityType: class, seminar, marketing, learning (Course Preparation), selfLearning, facultyDevelopment, travelling, others,
   complaint (Raise Complaint); new: complaints, troubleshooting, techSupport, repair, labMaintenance, examAdmit, vpnAssign.

CUPBOARDS, SHELVES AND BOXES (Inventory > "Cupboards & shelves" tab)
   Add a cupboard (name + room), shelves inside it and boxes on a shelf. Add items to a shelf or a box: any item
   (name, quantity such as "5", "4&2" or "NA", type, condition, remarks) or a product from Inventory (its ID,
   serial and condition are shown and the move is logged). "Storage report" shows the paper-style register:
   one table per cupboard, shelf written once with its items (Location, Box, Name, Quantity, Remarks + every
   detail), with Print and Excel (one sheet per cupboard + an "All cupboards" sheet). Staff can add and edit;
   only an admin can delete a cupboard, shelf or box. Also under Reports > "Storage (cupboards)".
   Saved in MongoDB collections "storage" and "storeItems" (or data/data.json).

IMPORT EXCEL INTO A CUPBOARD OR SHELF (Inventory > "Cupboards & shelves" > "Import Excel")
   The button beside "Add shelf" uses the Shelf and Box columns of the sheet (new shelves and boxes are created; an empty
   Shelf means the same shelf as the row above). The button on a shelf puts every row on that shelf. Only "Item name" is
   required. Every row is checked and listed first; nothing is saved until you press "Add rows". Rows with a problem and
   rows already stored there are skipped. An admin can tick "Also add each row to the Products list" to give each item
   its own product ID. "Download template" gives an empty sheet with the right columns.

FIELD CHECKS
   A red star marks a required field. Mistakes are shown under the field when you press Save. The server checks again.

IMPORT PRODUCTS (Inventory > "Import Excel / JSON")
   The popup shows the columns, an Excel template to download and a JSON example. Upload a .xlsx, .json or
   .csv file: every row becomes a product (staff imports become requests for the admin). Rows with problems are
   skipped and listed with the reason. Required: Product name, Product type.

WARRANTY STAR AND PHOTOS
   A gold star sits beside a product's name while it is inside its warranty years. Open the device popup and
   press "Remove star" to hide it for that product ("Show star" brings it back).
   Add / Edit Product has "Add photo": the image is stored like invoices (MongoDB invoice_files as binary, or
   data/uploads) and shows as the product picture in Inventory, the device popup and the Asset register report.

DEVICE DETAILS
   Click a device name anywhere (dashboard, inventory, assignments, basket, locations, history, trash) to open its
   details popup: serial, location, system, employee, purchase, warranty, invoice, notes and recent history.
   Buttons: Edit, Not working / Mark working, and Dead (asks to confirm with a reason and date, then moves it to
   the Dead stock list in Assignments > Trash).

WARRANTY
   In Add / Edit Product the warranty is a number of years (−1 / +1 buttons, 0-20), starting on the purchase
   date. No end date is typed or shown; lists show e.g. "2 yrs" with Active / Ends in N d / Expired.
   Older data with an end date is turned into years automatically.

REPORTS (Manage > Reports, admin)
   Six main report cards (Asset register, Employee allocation, Maintenance, Stock transactions, Dead stock,
   Inventory summary) and a
   "More reports" row. Click one and it shows below. Reports: Inventory summary, Asset register, Employee allocation, Products by location,
   Maintenance, Stock transactions, Movement history, Stock log, Dead stock, Product requests.
   Each opens as a table on screen with filters (product type, location, status, condition, employee ... and a
   date range), a search box and a totals row; "Export to Excel" downloads exactly the filtered rows;
   "Export all to Excel" downloads one workbook with a sheet per report. Dashboard, Inventory, Stock
   Transactions (with the current filters) and Trash also have an Excel button. Staff can export Trash and the stock log.

MONGODB ATLAS (optional locally, required on Vercel)
1. pip install -r requirements.txt          (installs pymongo and bcrypt)
2. Open .env and replace the example MONGODB_URI with your Atlas connection string (real password in it).
   Optional: change SECRET_KEY to any long random text.
3. python server.py   ->  it prints "Data is stored in: MongoDB Atlas (database 'assetdesk')".
On the first start the server copies your current data/data.json, logins and data/uploads files into Atlas.
Atlas collections: assets, people, systems, movements, transactions, maintenance, requests, users, settings,
and invoice_files: each invoice (PDF / image) is one document holding the file itself as BSON binary data
("data"), with its name, contentType, size, uploadedBy and uploadedOn. Files saved in GridFS by v2.4-2.6 still open
and are copied into invoice_files on the next start. Leave the example MONGODB_URI in .env to use local files.
.env holds your database password: it is in .gitignore, so it is never pushed to GitHub.

VERCEL
Push this folder to GitHub (without .env), import it in Vercel (Framework Preset: Other; vercel.json sets the
build), add MONGODB_URI, MONGODB_DB and SECRET_KEY under Settings > Environment Variables, and allow 0.0.0.0/0 in
Atlas > Network Access. Invoice files are limited to 3 MB on Vercel. Full steps: see the guide in the thread.

FILES
server.py                Backend: login, roles, all rules, IDs, statuses, assignments, repairs, validation, reports, Excel (.xlsx) export, uploads.
requirements.txt         Python dependencies (pymongo and bcrypt, only needed for MongoDB Atlas).
.env                     Your settings: MONGODB_URI, MONGODB_DB, SECRET_KEY (private, not pushed to GitHub).
.env.example             The same file with example values, safe to share.
api/index.py             Vercel entry point (runs server.py).
vercel.json              Vercel settings: builds frontend/ into static/, sends /api/* to api/index.py.
data/data.json           Your live inventory data when not using Atlas.
data/demo_data.json      Demo data used by Settings > Reset demo data.
data/secret.key          Key that signs login cookies (created on first run).
data/users.json          The two test accounts when not using MongoDB.
data/uploads/            Uploaded invoice files when not using Atlas.
static/                  The built React app (made by `npm run build`; do not edit by hand).
frontend/                React source code (Vite project):
  package.json, vite.config.js, index.html
  public/                Pictures: advpro-banner.png and advpro-logo.png (phones) on the sign-in page, favicon.svg (tab icon).
  src/main.jsx           Starts React.
  src/App.jsx            App shell: login check, sidebar menu, pages, basket, modals.
  src/api.js             Calls to the Python backend (/api/...).
  src/utils.js           Shared helpers (money, dates, icons, drag & drop, dead-stock maths).
  src/components/shell.jsx  Left menu, top bar and the search over products, employees and locations.
  src/validate.js        Field checks used by the forms.
  src/style.css          Styling.
  src/components/        ui.jsx (buttons, tags, modal, form fields), modals.jsx (all forms),
                         shelfimport.jsx (Excel into a cupboard), devices.jsx, dragdrop.jsx (basket, drop zones, lab systems), trash.jsx (Trash + reports)
  src/pages/             One file per screen: Dashboard, Inventory, Maintenance, Transactions, Assignments,
                         Requests, Employees, EmployeeDetail, Locations, LocationDetail, Reports, Settings, Login
