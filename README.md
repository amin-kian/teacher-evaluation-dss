# سامانه ارزیابی استادان (Teacher Evaluation Decision Support System)

## English summary

A Persian, right-to-left Flask web application for university course evaluation: administrators manage users, the academic structure, versioned question sets and evaluation windows, while professors and students see read-only dashboards and "my classes" pages. Every question-set edit posts an ordinary HTML form, yet the draft workspace patches individual question cards over `fetch` when JavaScript is available. Evaluations have no draft stage — the stored status is `OPEN`/`CLOSED` and the visible state (`SCHEDULED`/`OPEN`/`CLOSED`) is derived from the time window, and submissions are stored anonymously with only a date, never a time.

## خلاصه فارسی

سامانهٔ وب ارزیابی استادان با Flask و SQLite، کاملاً فارسی و راست‌به‌چپ: مدیر سیستم کاربران، ساختار آموزشی (گروه، درس، نیم‌سال، کلاس، ثبت‌نام)، مجموعه‌سؤال‌های نسخه‌دار و ارزشیابی‌های کلاس را مدیریت می‌کند؛ استاد و دانشجو پیشخوان و صفحهٔ «کلاس‌های من» را می‌بینند. مجموعهٔ سؤال پیش‌نویس در «کارگاه» بدون بارگذاری مجدد صفحه ویرایش می‌شود، ولی هر عمل هنوز یک فرم معمولی است و بدون جاوااسکریپت هم کار می‌کند. ارزشیابی مرحلهٔ پیش‌نویس ندارد؛ وضعیت ذخیره‌شده `OPEN`/`CLOSED` است و وضعیت نمایشی (`SCHEDULED`/`OPEN`/`CLOSED`) از بازهٔ زمانی محاسبه می‌شود. پاسخ‌ها بی‌نام و تنها با تاریخ (بدون ساعت) ذخیره می‌شوند.

## قابلیت‌ها بر اساس نقش

### مدیر سیستم (`ADMIN`)

- ورود از `/login` با نام کاربری `admin`؛ پیشخوان هاب شامل خوش‌آمد با نام، نشان نقش، تاریخ جلالی، کاشی‌های آماری (کاربران فعال، ثبت‌نام‌های در انتظار تأیید، کلاس‌های نیم‌سال فعال، ارزشیابی‌های باز، ارزشیابی‌های زمان‌بندی‌شده، پرسش‌نامه‌های منتشرشده، نیم‌سال فعال)، هشدار «هیچ نیم‌سال فعالی تعیین نشده»، دکمه‌های دسترسی سریع و کارت هر بخش.
- **کاربران:** فهرست با جست‌وجوی زنده، فیلتر نقش/وضعیت و صفحه‌بندی ۱۵تایی؛ ساخت حساب فعال دانشجو یا استاد؛ ویرایش نام، کد و وضعیت؛ تغییر گذرواژه در فرم مجزا؛ تغییر وضعیت با دیالوگ تأیید.
- **تأیید ثبت‌نام‌ها:** تأیید یا رد هر درخواست و «تأیید گروهی» درخواست‌های تیک‌خورده؛ نشان زندهٔ تعداد در انتظار روی منوی کناری.
- **ساختار آموزشی:** گروه‌های آموزشی، درس‌ها، نیم‌سال‌ها و کلاس‌های ارائه‌شده با جست‌وجوی زنده، فیلترها (بدون دکمهٔ اعمال/جست‌وجو)، صفحه‌بندی ۱۵تایی و غیرفعال‌سازی به‌جای حذف؛ نیم‌سال‌ها با انتخابگر تاریخ جلالی؛ در فهرست کلاس‌ها فیلتر پیش‌فرض «نیم‌سال فعال» با گزینهٔ «همه نیم‌سال‌ها».
- **فهرست کلاس:** افزودن یک دانشجو با جست‌وجوی زنده (`search-select`)، افزودن گروهی با چسباندن چند شمارهٔ دانشجویی، حذف (`DROPPED`) و بازگردانی ثبت‌نام، فیلتر فعال/حذف‌شده و شمارش زندهٔ دانشجویان فعال.
- **مجموعه‌سؤال‌ها:** ایجاد و ویرایش عنوان/نسخه/توضیح، انتشار، بایگانی و حذف پیش‌نویس؛ کارگاه سؤال (`/admin/question-sets/<id>`) با افزودن، ویرایش متن، فعال/غیرفعال‌کردن، بالا/پایین بردن و حذف سؤال بدون بارگذاری مجدد صفحه، شمارندهٔ تغییرات ذخیره‌نشده و دیالوگ «ذخیره و خروج / نادیده گرفتن / ماندن».
- **ارزشیابی‌ها:** ایجاد یک ارزشیابی با شروع «همین الان» یا بازهٔ جلالی دلخواه، ایجاد گروهی برای کلاس‌های تیک‌خورده، ویرایش بازه، بستن و بازکردن دستی، فهرست با فیلتر وضعیت (`زمان‌بندی‌شده`/`باز`/`پایان‌یافته`) و نیم‌سال، و صفحهٔ جزئیات با نتایج بی‌نام (فقط با دست‌کم ۳ پاسخ).
- آمار زندهٔ پیشخوان و نشان‌ها از پایگاه‌داده خوانده می‌شوند (بدون دادهٔ ثابت در قالب).

### استاد (`PROFESSOR`)

- ثبت‌نام عمومی در `/register`؛ حساب تا تأیید مدیر `PENDING` است و ورود ممکن نیست.
- پیشخوان با کاشی «کلاس‌های من در نیم‌سال فعال» و کارت بخش کلاس‌ها.
- «کلاس‌های من» (`/professor/classes`): فهرست خواندنی کلاس‌های خود، گروه‌بندی‌شده بر اساس نیم‌سال (نیم‌سال فعال اول)، شامل نام درس، کد درس، کد گروه و نام استاد.
- نمایش نمرهٔ ارزشیابی یا نمودار به استاد هنوز پیاده نشده است (به «نقشه راه» نگاه کنید).

### دانشجو (`STUDENT`)

- ثبت‌نام عمومی در `/register`؛ حساب تا تأیید مدیر `PENDING` است.
- پیشخوان با کاشی «کلاس‌های من در نیم‌سال فعال» و کارت بخش کلاس‌ها.
- «کلاس‌های من» (`/student/classes`): کلاس‌هایی که ثبت‌نام فعال دارند، گروه‌بندی‌شده بر اساس نیم‌سال و با نمایش نشان «نیم‌سال فعال».
- فرم پاسخ‌دهی به ارزشیابی در رابط کاربری وجود ندارد؛ منطق ثبت مشارکت و پاسخ در لایهٔ سرویس هست (به «نقشه راه» نگاه کنید).

## پشتهٔ فناوری

| لایه | فناوری | نسخهٔ نصب‌شده در محیط تازه |
| --- | --- | --- |
| زبان | Python | 3.14.6 (تست‌شده) |
| وب | Flask | 3.1.3 |
| ORM | Flask-SQLAlchemy / SQLAlchemy | 3.1.1 / 2.1.10 |
| فرم و CSRF | Flask-WTF / WTForms | 1.3.0 / 3.3.2 |
| قالب | Jinja2 | 3.1.6 |
| سرور WSGI (توسعه) | Werkzeug | 3.1.9 |
| تاریخ شمسی | jdatetime (و jalali_core) | 6.1.1 (1.0.1) |
| پایگاه‌داده | SQLite (کتابخانهٔ استاندارد پایتون) | فایل `instance/teacher_evaluation.db` |
| آزمون | pytest | 9.2.0 |
| سمت کلاینت | JavaScript وانیلا (بدون فریم‌ورک، بدون CDN) | — |
| فونت | Vazirmatn (متغیر، میزبانی محلی) | `app/static/fonts/Vazirmatn[wght].woff2` |
| آیکون | Sprite SVG داخلی | `app/static/icons/sprite.svg` |

نکته‌ها:

- `requirements.txt` فقط نام بسته‌ها را دارد و نسخه‌ها را قید نمی‌کند؛ نسخه‌های جدول بالا نتیجهٔ نصب تازه در همین مخزن است. برای تکرارپذیری، قید کردن نسخه‌ها توصیه می‌شود.
- Chart.js در پروژه استفاده نشده است (هیچ نموداری در رابط کاربری نیست).
- کد از `datetime.UTC` و حاشیه‌نویسی‌های `X | None` استفاده می‌کند؛ اجرا فقط روی Python 3.14.6 آزموده شده است.

## شروع سریع

### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
flask --app app init-db
flask --app app seed-demo
flask --app app run
```

### Windows (PowerShell)

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
flask --app app init-db
flask --app app seed-demo
flask --app app run
```

در `cmd.exe` خط فعال‌سازی `.venv\Scripts\activate.bat` است. سپس در مرورگر به این نشانی بروید:

```
http://127.0.0.1:5000
```

دستورهای موجود (از `flask --app app --help`):

| دستور | کار |
| --- | --- |
| `flask --app app init-db` | ساخت جدول‌ها و ساخت مدیر پیش‌فرض `admin / admin123` اگر وجود نداشته باشد |
| `flask --app app init-db --reset` | ابتدا همهٔ جدول‌ها را حذف و سپس بازسازی می‌کند (همهٔ داده‌ها از بین می‌رود) |
| `flask --app app seed-demo` | ساخت دادهٔ نمونهٔ توسعه؛ اجرای مکرر بی‌خطر است |
| `flask --app app routes` | نمایش نقشهٔ کامل مسیرها |
| `flask --app app run` | اجرای سرور توسعه روی `http://127.0.0.1:5000` |
| `flask --app app shell` | پوستهٔ تعاملی Flask |

نکات مهم:

- **اول محیط مجازی را فعال کنید.** اگر `flask: command not found` گرفتید، venv فعال نشده یا `pip install -r requirements.txt` اجرا نشده است. جایگزین همیشه‌کار: `python -m flask --app app run`.
- اگر `pytest` نتوانست `app` را import کند، از ریشهٔ مخزن و با `python -m pytest` اجرا کنید (بخش «عیب‌یابی»).
- پیش از هر استفادهٔ واقعی، گذرواژهٔ `admin` را عوض کنید و `SECRET_KEY` را در محیط تنظیم کنید؛ مقدار پیش‌فرض `development-only-change-me` است.
- تنظیمات از `config.py` خوانده می‌شود: `DATABASE_URL` (پیش‌فرض `sqlite:///teacher_evaluation.db`) و `SECRET_KEY`. برای نمونه: `DATABASE_URL=sqlite:////tmp/test.db flask --app app init-db`.
- مهاجرت پایگاه‌داده (Alembic) وجود ندارد؛ تغییر مدل‌ها با `init-db --reset` اعمال می‌شود.

## حساب‌های نمونه

خروجی `flask --app app seed-demo` این حساب‌ها را می‌سازد:

| نقش | نام کاربری | گذرواژه | نام |
| --- | --- | --- | --- |
| مدیر سیستم | `admin` | `admin123` | مدیر سیستم |
| استاد | `9001` | `Demo@1234` | دکتر علی رضایی |
| استاد | `9002` | `Demo@1234` | دکتر مریم کریمی |
| استاد | `9003` | `Demo@1234` | دکتر حسین محمدی |
| دانشجو | `40001` | `Demo@1234` | زهرا احمدی |
| دانشجو | `40002` | `Demo@1234` | محمد حسینی |
| دانشجو | `40003` | `Demo@1234` | فاطمه محمدی |
| دانشجو | `40004` | `Demo@1234` | امیر کاظمی |
| دانشجو | `40005` | `Demo@1234` | سارا موسوی |
| دانشجو | `40006` | `Demo@1234` | رضا جعفری |
| دانشجو | `40007` | `Demo@1234` | نرگس صادقی |
| دانشجو | `40008` | `Demo@1234` | مهدی رحیمی |
| دانشجو | `40009` | `Demo@1234` | الهام شریفی |
| دانشجو | `40010` | `Demo@1234` | پویا اکبری |

داده‌ای که `seed-demo` می‌سازد: ۳ استاد، ۱۰ دانشجو، ۲ گروه آموزشی (کامپیوتر، ریاضی)، ۴ درس، ۱ نیم‌سال فعال «نیم‌سال اول ۱۴۰۵-۱۴۰۶» (۱۴۰۵/۰۷/۰۱ تا ۱۴۰۵/۱۱/۱۰)، ۵ کلاس با ۵ تا ۱۰ ثبت‌نام فعال، ۱ مجموعهٔ سؤال منتشرشده «پرسش‌نامه ارزشیابی استاد — نسخه ۱» با ۵ سؤال، و ۱ ارزشیابی باز برای کلاس اول با ۴ پاسخ بی‌نام و ۴ مشارکت تا پنل نتایج از ابتدا دیده شود. اجرای دوباره چیزی را تکرار نمی‌کند (آزمون‌شده: پس از دو بار اجرا هنوز ۱ مدیر، ۳ استاد و ۱۰ دانشجو).

> **هشدار امنیتی:** `admin123` و `Demo@1234` فقط برای محیط توسعه‌اند. پیش از هر استفادهٔ واقعی، گذرواژهٔ مدیر را از `/admin/users` → ویرایش → «تغییر گذرواژه» عوض کنید، حساب‌های نمونه را غیرفعال کنید و `SECRET_KEY` را تغییر دهید.

## اجرای آزمون‌ها

```bash
pytest -q
# یا اگر pytest نتوانست app را import کند:
python -m pytest -q
```

نتیجهٔ اجرا در محیط تازه: **۱۹۹ تست موفق** (حدود ۸۰ ثانیه؛ هشدارهای `datetime.utcnow` فقط هشدارند).

| فایل | تعداد | پوشش |
| --- | --- | --- |
| `tests/test_auth_users.py` | 49 | ثبت‌نام و ورود، نام کاربری = کد، قواعد کد و گذرواژه، رد شدن نامِ دارای رقم، خطاهای چسبیده به فیلد، عدم افشای وضعیت حساب با گذرواژهٔ نادرست، تأیید/رد/تأیید گروهی، ویرایش و تغییر گذرواژه و وضعیت، CSRF، ویژگی‌های فیلدهای اعتبارنامه در HTML |
| `tests/test_academic.py` | 34 | نگهبان‌های نقش، CRUD و فعال/غیرفعال‌سازی گروه/درس/نیم‌سال/کلاس، یکتایی نرمال‌شده، تبدیل و اعتبارسنجی تاریخ جلالی، فعال‌سازی اتمیک نیم‌سال، فیلتر و قطعه‌های `?partial=1` فهرست‌ها، درگاه‌های JSON جست‌وجو، ثبت‌نام تک/گروهی/حذف/بازگردانی، صفحه‌های «کلاس‌های من» |
| `tests/test_evaluations.py` | 28 | چرخهٔ ارزشیابی: وضعیت مشتق‌شده و مرزهای بازه، نبود `DRAFT`، «همین الان» در برابر زمان‌بندی‌شده، ایجاد گروهی، قفل کلاس/مجموعه پس از پاسخ، ثبت پاسخ و مشارکت بی‌نام، آستانهٔ ۳ پاسخ، ثابت بودن گزینه‌ها، مسیرهای مدیر |
| `tests/test_models.py` | 17 | قیدهای یکتایی و CHECK، نبود ستون پیوند میان مشارکت و پاسخ‌ها، ساخت مدیر با گذرواژهٔ هش‌شده در `init-db` |
| `tests/test_navigation.py` | 28 | رجیستری ناوبری (گروه‌ها، صفحه در برابر کنش، دسترسی هر نقش)، پوستهٔ مدیر و اعضا، `aria-current`، نشان زندهٔ تأییدها، کاشی‌ها و هشدار نیم‌سال، `data-label` در همهٔ سلول‌های جدول، نشانه‌گذاری CSS، `seed-demo` |
| `tests/test_page_nav.py` | 33 | مسیر راهنما، دکمهٔ بازگشت، `next` امن، حفظ فیلترهای فهرست در ویرایش/ایجاد، نبود مسیر راهنما در پیشخوان، `seed-demo` |
| `tests/test_question_workspace.py` | 10 | قلاب‌های صفحهٔ کارگاه و قطعهٔ `?partial=1`، حالت خالی، خواندنی بودن مجموعهٔ منتشرشده، قرارداد JSON برای افزودن/ویرایش/جابه‌جایی/حذف، رد متن خالی و تکراری نرمال‌شده، `403` روی مجموعهٔ غیرپیش‌نویس، تغییرمسیر بدون اسکریپت به `#question-<id>`، فقط مدیر |

## قواعد کاری

| قاعده | جزئیات (همه در کد اجرا می‌شوند) |
| --- | --- |
| نقش‌ها | `ADMIN`، `PROFESSOR`، `STUDENT` (قید CHECK روی `users.role`). ساخت حساب مدیر از رابط کاربری ممکن نیست؛ `create_user` فقط دانشجو و استاد می‌پذیرد |
| ثبت‌نام خودکار | `/register` برای دانشجو و استاد؛ حساب با وضعیت `PENDING` ساخته می‌شود و تا تأیید مدیر نمی‌تواند وارد شود. وضعیت‌ها: `PENDING`، `ACTIVE`، `REJECTED`، `DISABLED` |
| نام کاربری = شمارهٔ دانشجویی / کد پرسنلی | ۳ تا ۲۰ رقم انگلیسی (`^[0-9]{3,20}$`)، در ستون `TEXT` تا صفر ابتدایی حفظ شود. تنها استثنا نام کاربری `admin` است |
| قواعد گذرواژه | ۶ تا ۶۴ نویسه از حروف و ارقام انگلیسی و `! @ # $ % ^ & * _ - . ?`؛ ذخیره فقط به‌صورت هش (Werkzeug) |
| قواعد نام | حروف فارسی/انگلیسی، فاصله و نیم‌فاصله؛ بدون رقم |
| کدهای آموزشی | گروه/درس: `^[A-Z0-9-]{2,20}$` (به حروف بزرگ تبدیل می‌شود)؛ کد گروه کلاس: `^[A-Z0-9]{1,10}$` |
| یک ارزشیابی برای هر کلاس | `class_evaluations.class_offering_id` یکتاست |
| هر دانشجو یک بار | `evaluation_participation` روی `(student_id, class_evaluation_id)` یکتاست؛ تلاش دوم خطای «قبلاً شرکت کرده» می‌دهد |
| پاسخ نهایی ویرایش‌شدنی نیست | هیچ مسیر یا تابعی برای ویرایش/حذف پاسخ وجود ندارد؛ `record_submission` فقط درج می‌کند و پاسخ ناقص را رد می‌کند |
| وزن برابر سؤال‌ها | میانگین کل = میانگین همهٔ پاسخ‌ها (بر پایهٔ `answer_options.score`)؛ وزن اختصاصی برای سؤال وجود ندارد |
| مقیاس امتیاز | ضعیف = ۱، متوسط = ۲، خوب = ۳، عالی = ۴ (قید `score BETWEEN 1 AND 4`). گزینه‌ها ثابت‌اند و قابل ویرایش نیستند؛ `POST /admin/options/<id>/edit` همیشه رد می‌شود |
| آستانهٔ نمایش نتایج | کمتر از ۳ پاسخ (`MIN_RESULTS_SUBMISSIONS = 3`) میانگین نمایش داده نمی‌شود و پیام «نتایج تنها پس از ثبت حداقل ۳ پاسخ…» دیده می‌شود |
| امتیاز استاد | میانگین وزنی میانگین کلاس‌ها با وزن تعداد پاسخ هر کلاس؛ تابع `professor_weighted_average` در `app/services/evaluations.py` نوشته شده ولی هیچ مسیر یا قالبی از آن استفاده نمی‌کند (نقشهٔ راه) |
| مجموعهٔ سؤال نسخه‌دار | `(title, version)` یکتا پس از نرمال‌سازی؛ وضعیت‌ها `DRAFT` → `PUBLISHED` → `ARCHIVED`. فقط `DRAFT` قابل ویرایش/انتشار/حذف است؛ انتشار دست‌کم یک سؤال فعال می‌خواهد؛ `ARCHIVED` پایانی است؛ مجموعهٔ استفاده‌شده در هر ارزشیابی نه بایگانی و نه حذف می‌شود |
| یکتایی سؤال | متن سؤال پس از نرمال‌سازی در همان مجموعه یکتاست؛ اختلاف در `ي/ی`، `ك/ک`، ارقام عربی/فارسی یا فاصله‌ها رد می‌شود |
| وضعیت ارزشیابی | ذخیره‌شده فقط `OPEN`/`CLOSED`؛ نمایشی `SCHEDULED` (پیش از `opens_at`)، `OPEN` (داخل بازه)، `CLOSED` (وضعیت `CLOSED` یا گذشته از `closes_at`). هیچ رکورد `DRAFT` وجود ندارد |
| پنجرهٔ زمانی | ورودی مدیر به وقت تهران است و به UTC ساده ذخیره می‌شود؛ پایان باید بعد از شروع باشد؛ بازکردن مجدد فقط وقتی `status = CLOSED` و `closes_at` در آینده باشد |
| قفل پس از اولین پاسخ | با وجود دست‌کم یک پاسخ، تغییر کلاس و مجموعهٔ سؤال ممنوع است ولی بازهٔ زمانی هنوز قابل ویرایش است |
| نیم‌سال | حداکثر یک نیم‌سال فعال؛ فعال‌سازی یک نیم‌سال بقیه را در همان تراکنش غیرفعال می‌کند؛ تاریخ شروع/پایان جلالی و سخت‌گیرانه اعتبارسنجی می‌شود |
| کلاس ارائه‌شده | یکتا روی `(course_id, semester_id, class_code)`؛ برای کلاس جدید فقط درس فعال و استاد `ACTIVE` قابل انتخاب است؛ مقادیر قبلی در ویرایش معتبر می‌مانند |
| ثبت‌نام | یکتا روی `(student_id, class_offering_id)`؛ حذف فقط `status` را `DROPPED` می‌کند و بازگردانی ممکن است |
| بدون حذف فیزیکی | گروه، درس، نیم‌سال و کلاس فقط `is_active` دارند و در فهرست‌ها با نشان «غیرفعال» می‌مانند |
| زمان‌ها | ذخیره به UTC ساده (`app/utils/times.py`)، نمایش به وقت تهران و تاریخ جلالی؛ `submitted_on` فقط تاریخ است |
| CSRF | همهٔ فرم‌های POST توکن CSRF دارند (`WTF_CSRF_ENABLED = True` در `config.py`)؛ در آزمون‌ها خاموش است |

## طراحی بی‌نام بودن پاسخ‌ها

### جداسازی «چه کسی شرکت کرد» از «چه پاسخ داد»

| جدول | ستون‌ها | نقش |
| --- | --- | --- |
| `evaluation_participation` | `student_id`, `class_evaluation_id` (یکتا) | فقط می‌گوید کدام دانشجو در کدام ارزشیابی شرکت کرده است |
| `evaluation_submissions` | `class_evaluation_id`, `submitted_on` (از نوع `Date`) | یک پاسخ‌برگ بی‌نام؛ هیچ ستون دانشجویی ندارد |
| `answers` | `submission_id`, `question_id`, `answer_option_id` | پاسخ هر سؤال، فقط متصل به `submission_id` |

- هیچ ستون یا کلید خارجی‌ای این دو گروه را به هم وصل نمی‌کند: پاسخ‌ها فقط به `submission_id` اشاره دارند و `submission_id` هیچ ارجاعی به دانشجو ندارد. آزمون `tests/test_models.py::test_anonymous_evaluation_tables_have_no_cross_link_columns` همین جداسازی را تضمین می‌کند.
- زمان ثبت فقط **تاریخ** است، نه زمان: `evaluation_submissions.submitted_on` از نوع `Date` است و `record_submission` تاریخ تقویم تهران را در آن می‌گذارد.
- شمار پاسخ‌ها (`evaluation_submissions`) و شمار دانشجویان شرکت‌کننده (`evaluation_participation`) جداگانه شمرده می‌شوند؛ صفحهٔ جزئیات هر دو عدد را نشان می‌دهد بدون آنکه بداند کدام دانشجو چه پاسخ داده است.
- پنل نتایج در `app/templates/components/evaluation_answers.html` همین را به کاربر یادآوری می‌کند: «پاسخ‌ها بی‌نام ثبت می‌شوند؛ هیچ شناسه‌ای پاسخ‌ها را به دانشجو مرتبط نمی‌کند و تاریخ ثبت تنها روز پاسخ‌دهی است.»

### آنچه در کد نیست (و در طرح درس خواسته شده بود)

- شناسه‌ها **عددی و خودافزا** هستند (`INTEGER PRIMARY KEY`)، نه UUID تصادفی؛ در سراسر مخزن هیچ استفاده‌ای از `uuid` وجود ندارد.
- جدول‌ها SQLite معمولی هستند؛ دستور یا pragma مربوط به `WITHOUT ROWID` در مخزن نیست.

### محدودیت باقیمانده

1. **ترتیب درج:** چون `id` خودافزاست، هر کس به پایگاه‌داده دسترسی داشته باشد می‌تواند ترتیب درج را ببیند. در `seed-demo` ردیف مشارکت هر دانشجو بلافاصله پیش از پاسخ‌برگ همان دانشجو درج می‌شود، پس در دادهٔ نمونه تناظر ترتیبی وجود دارد. در استفادهٔ واقعی هم اگر پاسخ‌دهی هم‌زمان با ثبت مشارکت در یک تراکنش انجام شود، همین همبستگی ترتیبی ممکن است.
2. **فایل SQLite:** بی‌نامی در سطح طرح‌واره است، نه رمزنگاری؛ هر کس به فایل `instance/teacher_evaluation.db` دسترسی داشته باشد همهٔ داده‌ها را می‌خواند.
3. **قرارداد سرویس:** `record_submission` خودش بررسی نمی‌کند که دانشجو قبلاً پاسخ داده است؛ این تضمین به `record_participation` و یکتایی `evaluation_participation` تکیه دارد. چون مسیر HTTP پاسخ‌دهی دانشجو هنوز وجود ندارد، این قرارداد فقط در لایهٔ سرویس و آزمون‌ها بررسی شده است.
4. **تک‌پاسخ:** اگر فقط یک نفر پاسخ دهد، میانگین همان پاسخ اوست. آستانهٔ ۳ پاسخ نمایش را پنهان می‌کند، ولی داده در پایگاه‌داده ذخیره شده است.

## پایگاه‌داده

نمودار زیر از روی مدل‌های واقعی `app/models.py` (۱۷ جدول) رسم شده است. نمایش آن به نمایشگر سازگار با Mermaid (مثل GitHub یا پیش‌نمایش VS Code) نیاز دارد.

```mermaid
erDiagram
    users {
        int id PK
        text username UK
        text password_hash
        text role
        text status
    }
    students {
        int id PK
        int user_id FK
        text student_number UK
        text first_name
        text last_name
    }
    professors {
        int id PK
        int user_id FK
        text personnel_code UK
        text first_name
        text last_name
    }
    departments {
        int id PK
        text name UK
        text code UK
        bool is_active
    }
    courses {
        int id PK
        int department_id FK
        text name
        text course_code UK
        bool is_active
    }
    semesters {
        int id PK
        text title UK
        date start_date
        date end_date
        bool is_active
    }
    class_offerings {
        int id PK
        int course_id FK
        int professor_id FK
        int semester_id FK
        text class_code
        bool is_active
    }
    enrollments {
        int id PK
        int student_id FK
        int class_offering_id FK
        text status
        datetime enrolled_at
    }
    question_sets {
        int id PK
        text title
        text version
        text description
        text status
        datetime published_at
    }
    questions {
        int id PK
        int question_set_id FK
        text text
        int display_order
        bool is_active
    }
    answer_options {
        int id PK
        int question_id FK
        text text
        int score
        int display_order
    }
    class_evaluations {
        int id PK
        int class_offering_id FK
        int question_set_id FK
        datetime opens_at
        datetime closes_at
        text status
    }
    evaluation_participation {
        int id PK
        int student_id FK
        int class_evaluation_id FK
    }
    evaluation_submissions {
        int id PK
        int class_evaluation_id FK
        date submitted_on
    }
    answers {
        int id PK
        int submission_id FK
        int question_id FK
        int answer_option_id FK
    }
    decision_rules {
        int id PK
        text metric
        text operator
        float threshold
        text recommendation
        int priority
    }
    recommendation_logs {
        int id PK
        int professor_id FK
        int semester_id FK
        int rule_id FK
        float metric_value
    }

    users ||--o| students : "پروفایل دانشجو"
    users ||--o| professors : "پروفایل استاد"
    departments ||--o{ courses : "دارد"
    courses ||--o{ class_offerings : "ارائه می‌شود"
    professors ||--o{ class_offerings : "تدریس می‌کند"
    semesters ||--o{ class_offerings : "در نیم‌سال"
    students ||--o{ enrollments : "ثبت‌نام"
    class_offerings ||--o{ enrollments : "فهرست کلاس"
    class_offerings ||--o| class_evaluations : "حداکثر یکی"
    question_sets ||--o{ questions : "شامل"
    questions ||--o{ answer_options : "چهار گزینه ثابت"
    question_sets ||--o{ class_evaluations : "پرسش‌نامه"
    class_evaluations ||--o{ evaluation_participation : "شرکت‌کنندگان"
    students ||--o{ evaluation_participation : "شرکت کرده"
    class_evaluations ||--o{ evaluation_submissions : "پاسخ‌برگ بی‌نام"
    evaluation_submissions ||--o{ answers : "پاسخ‌ها"
    questions ||--o{ answers : "به سؤال"
    answer_options ||--o{ answers : "گزینه"
    professors ||--o{ recommendation_logs : "برای"
    semesters ||--o{ recommendation_logs : "در"
    decision_rules ||--o{ recommendation_logs : "بر پایه"
```

### توصیف جدول‌ها (یک خط برای هر جدول)

| جدول | توضیح |
| --- | --- |
| `users` | حساب‌های ورود؛ نام کاربری، هش گذرواژه، نقش و وضعیت |
| `students` | پروفایل دانشجو (نام، نام خانوادگی، شمارهٔ دانشجویی) متصل به یک کاربر |
| `professors` | پروفایل استاد (نام، نام خانوادگی، کد پرسنلی) متصل به یک کاربر |
| `departments` | گروه‌های آموزشی با نام و کد یکتا و پرچم فعال |
| `courses` | درس‌های هر گروه با کد یکتا و پرچم فعال |
| `semesters` | نیم‌سال‌ها با عنوان یکتا، تاریخ شروع/پایان و پرچم فعال (حداکثر یکی فعال) |
| `class_offerings` | کلاس‌های ارائه‌شده: درس، استاد، نیم‌سال و کد گروه، یکتا روی سه‌تایی درس/نیم‌سال/کد گروه |
| `enrollments` | ثبت‌نام دانشجو در کلاس با وضعیت `ACTIVE`/`DROPPED`، یکتا روی (دانشجو، کلاس) |
| `question_sets` | پرسش‌نامه‌های نسخه‌دار با وضعیت `DRAFT`/`PUBLISHED`/`ARCHIVED` |
| `questions` | سؤال‌های هر مجموعه با متن، ترتیب نمایش و پرچم فعال |
| `answer_options` | گزینه‌های ثابت هر سؤال (امتیاز ۱ تا ۴) |
| `class_evaluations` | ارزشیابی هر کلاس: مجموعهٔ سؤال، بازهٔ UTC و وضعیت `OPEN`/`CLOSED` |
| `evaluation_participation` | نیمهٔ شناساننده: «کدام دانشجو در کدام ارزشیابی شرکت کرد» (بدون هیچ پیوندی به پاسخ‌ها) |
| `evaluation_submissions` | پاسخ‌برگ بی‌نام: فقط ارزشیابی و تاریخ روز |
| `answers` | پاسخ هر سؤال یک پاسخ‌برگ، یکتا روی (پاسخ‌برگ، سؤال) |
| `decision_rules` | **استفاده‌نشده:** قواعد تصمیم (معیار، عملگر، آستانه، توصیه، اولویت) |
| `recommendation_logs` | **استفاده‌نشده:** ثبت توصیه‌های تولیدشده برای استاد در یک نیم‌سال |

- در ۶ جدول (`students`، `professors`، `departments`، `courses`، `semesters`، `question_sets`) ستون `search_key` وجود دارد که پیش از درج/به‌روزرسانی با رویداد SQLAlchemy از متن نرمال‌شده پر می‌شود و جست‌وجوی زنده روی آن انجام می‌شود.
- `decision_rules` و `recommendation_logs` فقط در `app/models.py` تعریف شده‌اند و هیچ سرویس، مسیر، قالب یا آزمونی از آن‌ها استفاده نمی‌کند.

## ساختار پروژه

```text
teacher-evaluation-dss/
├── app/
│   ├── __init__.py           # create_app، فیلترهای Jinja (jalali/tehran/persian_digits)، دستورهای init-db و seed-demo
│   ├── extensions.py         # نمونه‌های db و csrf
│   ├── models.py             # ۱۷ مدل SQLAlchemy و رویداد پرکردن search_key
│   ├── auth.py               # ورود/ثبت‌نام/خروج، login_required و role_required
│   ├── routes.py             # صفحهٔ ریشه، سه پیشخوان و «کلاس‌های من» دانشجو/استاد
│   ├── admin.py              # Blueprint مدیر: کاربران، تأیید ثبت‌نام‌ها، گذرواژه و وضعیت
│   ├── academic.py           # Blueprint مدیر: گروه، درس، نیم‌سال، کلاس، ثبت‌نام، درگاه‌های JSON
│   ├── evaluation.py         # Blueprint مدیر: مجموعه‌سؤال‌ها، کارگاه سؤال، ارزشیابی‌ها
│   ├── navigation.py         # رجیستری ناوبری نقش‌محور (منو، کشو، کارت‌های پیشخوان)
│   ├── services/             # منطق دامنه و اعتبارسنجی، مستقل از لایهٔ HTTP
│   │   ├── users.py          # ساخت/ویرایش کاربر، تأیید، تغییر وضعیت و گذرواژه
│   │   ├── departments.py    # گروه‌های آموزشی
│   │   ├── courses.py        # درس‌ها
│   │   ├── semesters.py      # نیم‌سال‌ها و نیم‌سال فعال
│   │   ├── classes.py        # کلاس‌های ارائه‌شده
│   │   ├── enrollments.py    # ثبت‌نام تک/گروهی، حذف، بازگردانی، فهرست‌های «کلاس‌های من»
│   │   ├── question_sets.py  # چرخهٔ DRAFT → PUBLISHED → ARCHIVED و سؤال‌ها
│   │   ├── evaluations.py    # وضعیت مشتق‌شده، ایجاد/ویرایش/باز/بستن، پاسخ و نتایج
│   │   ├── dashboard.py      # دادهٔ کاشی‌های پیشخوان
│   │   ├── page_nav.py       # مسیر راهنما، دکمهٔ بازگشت و next امن
│   │   ├── seed.py           # دادهٔ نمونهٔ seed-demo
│   │   ├── validation.py     # الگوهای کد، گذرواژه، نام و کدهای آموزشی
│   │   ├── text.py           # واسط سازگاری برای ابزارهای متن/جست‌وجو
│   │   └── errors.py         # کلاس ServiceError
│   ├── utils/
│   │   ├── search.py         # نرمال‌سازی متن فارسی/عربی، ارقام و ساخت search_key
│   │   └── times.py          # UTC ساده در پایگاه‌داده، نمایش به وقت تهران، رشته‌های جلالی
│   ├── templates/
│   │   ├── base.html         # پوستهٔ مشترک: پوستهٔ مدیر/اعضا، کشو، دیالوگ تأیید، اسکریپت‌ها
│   │   ├── dashboard.html    # پیشخوان هاب برای هر سه نقش
│   │   ├── login.html        # ورود
│   │   ├── 403.html          # نبود دسترسی
│   │   ├── csrf_error.html   # خطای توکن CSRF
│   │   ├── auth/             # ثبت‌نام و صفحهٔ «ثبت‌نام انجام شد»
│   │   ├── admin/            # ۲۰ قالب: کاربران، تأییدها، ساختار آموزشی، مجموعه‌سؤال، ارزشیابی
│   │   ├── student/          # classes.html (کلاس‌های من)
│   │   ├── professor/        # classes.html (کلاس‌های من)
│   │   └── components/       # ۳۴ کامپوننت: دکمه، فیلد، جدول، نشان، کاشی، منو، کشو، دیالوگ، انتخابگر جلالی، جست‌وجوی زنده و…
│   ├── static/
│   │   ├── css/tokens.css    # توکن‌های رنگ/فاصله/شعاع (نسخهٔ آمادهٔ حالت تاریک)
│   │   ├── css/app.css       # کامپوننت‌ها و چیدمان پاسخ‌گو
│   │   ├── js/app.js         # کشو، دیالوگ تأیید، منوی کناری، جلوگیری از ارسال دوباره
│   │   ├── js/live-list.js   # جست‌وجو/فیلتر زنده و جای‌گذاری قطعه‌های ?partial=1
│   │   ├── js/search-select.js # جست‌وجو-انتخاب با ARIA و ناوبری کلید
│   │   ├── js/input-guard.js # راهنمای صفحه‌کلید انگلیسی در فیلدهای اعتبارنامه
│   │   ├── js/question_set_editor.js # کارگاه سؤال: fetch، وصلهٔ کارت‌ها، شمارندهٔ تغییرات
│   │   ├── fonts/            # Vazirmatn[wght].woff2
│   │   └── icons/sprite.svg  # آیکون‌های SVG
├── tests/                    # ۷ فایل، ۱۹۹ تست (بخش «اجرای آزمون‌ها»)
├── config.py                 # Config و TestingConfig (CSRF خاموش، SQLite در حافظه)
├── pytest.ini                # pythonpath = . و testpaths = tests
├── requirements.txt          # Flask، Flask-SQLAlchemy، flask-wtf، jdatetime، pytest
├── SPEC.md                   # نیازمندی‌های محصول و استانداردها
├── DESIGN.md                 # سیستم طراحی و الگوهای رابط کاربری
├── README.md                 # همین فایل
└── instance/                 # پایگاه‌دادهٔ SQLite (در .gitignore)
```

## مسیرهای اصلی

فهرست کامل با `flask --app app routes` (۷۲ مسیر) دیده می‌شود. مسیرهای POST همه توکن CSRF می‌خواهند و کنترل دسترسی نقش‌ها با `role_required` انجام می‌شود (دسترسی نقش اشتباه → صفحهٔ `403`).

### عمومی و احراز هویت

| مسیر | متد | نقش | کار |
| --- | --- | --- | --- |
| `/` | GET | همه | هدایت به پیشخوان نقش یا `/login` |
| `/login` | GET, POST | عمومی | ورود؛ نام کاربری `admin` یا کد دانشجویی/پرسنلی |
| `/register` | GET, POST | عمومی | ثبت‌نام دانشجو یا استاد؛ حساب در انتظار تأیید مدیر |
| `/logout` | POST | واردشده | خروج از حساب |

### مدیر سیستم — کاربران و پیشخوان

| مسیر | متد | نقش | کار |
| --- | --- | --- | --- |
| `/admin` | GET | ADMIN | پیشخوان هاب با کاشی‌ها، دسترسی سریع و کارت بخش‌ها |
| `/admin/users` | GET | ADMIN | فهرست کاربران با جست‌وجوی زنده، فیلتر نقش/وضعیت، صفحه‌بندی ۱۵تایی |
| `/admin/users/new` | GET, POST | ADMIN | ساخت حساب فعال دانشجو یا استاد |
| `/admin/users/<id>/edit` | GET, POST | ADMIN | ویرایش نام، کد و وضعیت کاربر |
| `/admin/users/<id>/password` | POST | ADMIN | تعیین گذرواژهٔ جدید |
| `/admin/users/<id>/status` | POST | ADMIN | تغییر وضعیت (فعال/غیرفعال) |
| `/admin/approvals` | GET | ADMIN | ثبت‌نام‌های در انتظار تأیید |
| `/admin/approvals/<user_id>/<action>` | POST | ADMIN | تأیید یا رد یک درخواست (`approve` / `reject`) |
| `/admin/approvals/bulk-approve` | POST | ADMIN | تأیید گروهی درخواست‌های تیک‌خورده |

### مدیر سیستم — ساختار آموزشی و ثبت‌نام

| مسیر | متد | نقش | کار |
| --- | --- | --- | --- |
| `/admin/departments` | GET | ADMIN | فهرست گروه‌های آموزشی |
| `/admin/departments/new` · `/<id>/edit` | GET, POST | ADMIN | ایجاد / ویرایش گروه |
| `/admin/departments/<id>/status` | POST | ADMIN | فعال/غیرفعال کردن گروه |
| `/admin/courses` | GET | ADMIN | فهرست درس‌ها |
| `/admin/courses/new` · `/<id>/edit` | GET, POST | ADMIN | ایجاد / ویرایش درس |
| `/admin/courses/<id>/status` | POST | ADMIN | فعال/غیرفعال کردن درس |
| `/admin/semesters` | GET | ADMIN | فهرست نیم‌سال‌ها (نیم‌سال فعال برجسته) |
| `/admin/semesters/new` · `/<id>/edit` | GET, POST | ADMIN | ایجاد / ویرایش نیم‌سال با تاریخ جلالی |
| `/admin/semesters/<id>/status` | POST | ADMIN | فعال‌سازی نیم‌سال (بقیه غیرفعال می‌شوند) |
| `/admin/classes` | GET | ADMIN | فهرست کلاس‌ها (فیلتر پیش‌فرض نیم‌سال فعال) |
| `/admin/classes/new` · `/<id>/edit` | GET, POST | ADMIN | ایجاد / ویرایش کلاس |
| `/admin/classes/<id>/status` | POST | ADMIN | فعال/غیرفعال کردن کلاس |
| `/admin/classes/<id>` | GET | ADMIN | جزئیات کلاس و فهرست ثبت‌نام‌ها (جست‌وجو و فیلتر فعال/حذف‌شده) |
| `/admin/classes/<id>/enrollments/add` | POST | ADMIN | افزودن یک دانشجو |
| `/admin/classes/<id>/enrollments/bulk` | POST | ADMIN | افزودن گروهی با شماره‌های دانشجویی |
| `/admin/enrollments/<id>/drop` | POST | ADMIN | حذف ثبت‌نام (وضعیت `DROPPED`) |
| `/admin/enrollments/<id>/restore` | POST | ADMIN | بازگردانی ثبت‌نام حذف‌شده |
| `/admin/api/professors?q=` · `/students?q=` · `/courses?q=` | GET | ADMIN | JSON برای جست‌وجو-انتخاب (فقط `ACTIVE`، حداکثر ۲۰ مورد) |

برای سازگاری با لینک‌های قدیمی، نام‌های جایگزین هم ثبت شده‌اند: `.../enroll`، `.../enrollments` و `.../enrollments/add` برای افزودن؛ `.../bulk-enroll` برای افزودن گروهی؛ `.../enrollments/<enrollment_id>/remove` معادل `drop`؛ و `.../toggle` در برابر `.../status` برای تغییر وضعیت گروه، درس، نیم‌سال و کلاس.

### مدیر سیستم — مجموعه‌سؤال‌ها و ارزشیابی‌ها

| مسیر | متد | نقش | کار |
| --- | --- | --- | --- |
| `/admin/question-sets` | GET | ADMIN | فهرست مجموعه‌سؤال‌ها با فیلتر وضعیت |
| `/admin/question-sets/new` · `/<id>/edit` | GET, POST | ADMIN | ایجاد / ویرایش عنوان، نسخه و توضیح |
| `/admin/question-sets/<id>` | GET | ADMIN | کارگاه سؤال؛ `?partial=1` فقط قطعهٔ فهرست سؤال‌ها را برمی‌گرداند |
| `/admin/question-sets/<id>/publish` | POST | ADMIN | انتشار پیش‌نویس (دست‌کم یک سؤال فعال) |
| `/admin/question-sets/<id>/archive` | POST | ADMIN | بایگانی مجموعهٔ منتشرشده (پایانی) |
| `/admin/question-sets/<id>/delete` | POST | ADMIN | حذف مجموعهٔ پیش‌نویس |
| `/admin/question-sets/<id>/questions` | POST | ADMIN | افزودن سؤال؛ پاسخ JSON در صورت درخواست، وگرنه تغییرمسیر به `#question-<id>` |
| `/admin/questions/<id>/edit` · `/toggle` · `/move` · `/delete` | POST | ADMIN | ویرایش متن، فعال/غیرفعال، جابه‌جایی ترتیب، حذف سؤال |
| `/admin/options/<id>/edit` | POST | ADMIN | همیشه رد می‌شود؛ گزینه‌های مقیاس ثابت‌اند |
| `/admin/evaluations` | GET | ADMIN | فهرست ارزشیابی‌ها با فیلتر وضعیت مشتق‌شده و نیم‌سال؛ `?partial=1` |
| `/admin/evaluations/new` | GET, POST | ADMIN | ایجاد ارزشیابی برای یک کلاس («همین الان» یا بازهٔ جلالی) |
| `/admin/evaluations/bulk` | GET, POST | ADMIN | ایجاد گروهی برای کلاس‌های تیک‌خوردهٔ بدون ارزشیابی |
| `/admin/evaluations/<id>/edit` | GET, POST | ADMIN | ویرایش بازهٔ زمانی (کلاس و مجموعه پس از پاسخ قفل‌اند) |
| `/admin/evaluations/<id>` | GET | ADMIN | جزئیات و پنل نتایج بی‌نام (آستانهٔ ۳ پاسخ) |
| `/admin/evaluations/<id>/open` · `/close` | POST | ADMIN | بازکردن مجدد / بستن دستی |

### استاد و دانشجو

| مسیر | متد | نقش | کار |
| --- | --- | --- | --- |
| `/professor` | GET | PROFESSOR | پیشخوان هاب استاد |
| `/professor/classes` | GET | PROFESSOR | «کلاس‌های من» خواندنی، گروه‌بندی بر اساس نیم‌سال |
| `/student` | GET | STUDENT | پیشخوان هاب دانشجو |
| `/student/classes` | GET | STUDENT | «کلاس‌های من» خواندنی، گروه‌بندی بر اساس نیم‌سال |

## یادداشت‌های طراحی و تجربهٔ کاربری

جزئیات کامل در [DESIGN.md](DESIGN.md) آمده است؛ خلاصه:

- **فایل سیستم طراحی:** `app/static/css/tokens.css` (رنگ، فاصله، شعاع ۱۱px، حلقهٔ فوکوس، انیمیشن؛ نسخهٔ آمادهٔ حالت تاریک با `:root[data-theme="dark"]` که کلید تغییر تم در رابط کاربری ندارد) و `app/static/css/app.css` (کامپوننت‌ها و چیدمان). هیچ فریم‌ورک CSS و هیچ منبع CDN استفاده نشده است.
- **راست‌به‌چپ و فارسی:** `<html lang="fa" dir="rtl">`، فونت Vazirmatn با میزبانی محلی، همهٔ متن‌ها فارسی؛ کدها، شماره‌ها و تاریخ‌ها با `dir="ltr"` نمایش داده می‌شوند.
- **تاریخ جلالی:** انتخابگر سه‌بخشی (سال، ماه با نام فارسی، روز) در فرم‌ها؛ تبدیل با `jdatetime` در سرور. ذخیره در پایگاه‌داده میلادی/UTC است و نمایش با فیلترهای `jalali`، `tehran` و ارقام فارسی `persian_digits` انجام می‌شود.
- **جست‌وجوی زنده:** هیچ دکمهٔ «جست‌وجو/اعمال» وجود ندارد؛ `app/static/js/live-list.js` با تأخیر ۲۵۰ms، لغو درخواست‌های کهنه، همگام‌سازی آدرس صفحه (search/filter/page) و جای‌گذاری قطعه‌های `?partial=1`. بدون جاوااسکریپت همان فرم با Enter کار می‌کند.
- **جست‌وجو-انتخاب:** `search_select` با نقش‌های ARIA (combobox/listbox)، ناوبری با کلید و برچسب نام + کد؛ داده از درگاه‌های JSON مدیر.
- **جدول‌های پاسخ‌گو:** هر سلول `data-label` هم‌نام سرستون دارد و زیر ۶۴۰px هر ردیف به کارت تبدیل می‌شود؛ در ۳۶۰px هیچ صفحه اسکرول افقی ندارد.
- **رجیستری ناوبری:** تنها منبع حقیقت `app/navigation.py` است؛ منوی کناری ۲۶۰px مدیر، نوار بالای استاد/دانشجو، کشو‌ی مشترک موبایل (تله فوکوس، بستن با `Escape` یا کلیک روی پرده، بازگشت فوکوس، قفل اسکرول) و کارت‌های پیشخوان همه از همین رجیستری ساخته می‌شوند. آیتم جاری `aria-current="page"` دارد و آیتم «تأیید ثبت‌نام‌ها» نشان زندهٔ تعداد را نشان می‌دهد.
- **الگوی کارگاه در برابر فرم ساده:** فقط کارگاه سؤال مجموعه‌سؤال (`question_set_detail.html` + `question_set_editor.js`) صفحهٔ کارگاهی است؛ بقیهٔ صفحه‌ها فرم سادهٔ سرور-محور می‌مانند. در کارگاه، رندر سرور منبع حقیقت است و اسکریپت فقط کارت‌ها را با HTML برگشتی سرور عوض می‌کند؛ نوار چسبان بالای صفحه شمارندهٔ تغییرات ذخیره‌نشده و دکمهٔ «ذخیره تغییرات» را همراه دارد و دیالوگ مشترک (`data-unsaved-dialog`) پیش از خروج یا انتشار/بایگانی/حذف گزینه‌های «ذخیره و خروج / نادیده گرفتن / ماندن» را نشان می‌دهد.
- **دیالوگ تأیید مشترک:** همهٔ کارهای حساس (تغییر وضعیت، حذف، بستن ارزشیابی، حذف ثبت‌نام) با `components/modal_confirm.html` و صفت `data-confirm` انجام می‌شوند، هرگز با `window.confirm`.
- **آیکون‌ها و دسترس‌پذیری:** آیکون‌ها از `app/static/icons/sprite.svg` با `aria-hidden`، پرش به محتوا با `skip-link`، برچسب و متن راهنمای هر فیلد، خطاهای درون‌خطی، جلوگیری از ارسال دوبارهٔ فرم (`app.js` و `input-guard.js`).
- **عملکرد روان:** هیچ درخواست شبکه‌ای برای فونت یا آیکون نیست؛ همهٔ دارایی‌ها از `app/static/` می‌آیند.

## نقشهٔ راه (طراحی‌شده، پیاده‌سازی‌نشده)

موارد زیر **هنوز در مخزن نیستند** و فقط برای ادامهٔ کار فهرست شده‌اند:

- **نتایج و نمودار برای استاد:** تابع `professor_weighted_average` در `app/services/evaluations.py` هست ولی هیچ مسیر/قالبی ندارد؛ صفحهٔ نتایج و نمودار (Chart.js هنوز اضافه نشده) باید ساخته شود.
- **فرم پاسخ‌دهی دانشجو:** توابع `record_participation`، `has_participated` و `record_submission` در سرویس و آزمون‌ها هستند، ولی مسیر HTTP و قالب پاسخ‌دهی وجود ندارد؛ صفحهٔ «ارزشیابی‌های باز من» و ثبت پاسخ با تضمین یک‌بار مصرف هنوز پیاده نشده است.
- **گزارش‌های مدیر و خروجی CSV:** هیچ صفحهٔ گزارش تجمیعی، رتبه‌بندی استادان یا خروجی CSV/Excel در کد نیست.
- **قواعد تصمیم و توصیه‌ها:** جدول‌های `decision_rules` و `recommendation_logs` فقط مدل‌اند؛ سرویس ارزیابی قواعد، موتور توصیه، صفحهٔ مدیریت قواعد و نمایش توصیه به استاد ساخته نشده است.
- **دادهٔ نمونهٔ نهایی و سناریوی ارائه:** `seed-demo` فعلی حداقلی است (یک ارزشیابی با چهار پاسخ)؛ دادهٔ کامل‌تر برای نمایش (چند ارزشیابی باز/زمان‌بندی‌شده/بسته، چند نیم‌سال، کاربران در انتظار) و سناریوی گام‌به‌گام ارائه هنوز تدوین نشده است.
- **شناسه‌های تصادفی و WITHOUT ROWID:** اگر طرح درس آن‌ها را الزامی می‌داند، باید بعداً به جدول‌های بی‌نامی اضافه شوند (بخش «آنچه در کد نیست»).

## عیب‌یابی

| نشانه | علت و راه‌حل |
| --- | --- |
| `flask: command not found` (یا `command not found: flask` در zsh) و `ModuleNotFoundError: No module named 'flask'` | محیط مجازی فعال نیست یا بسته‌ها نصب نشده‌اند. `source .venv/bin/activate` (ویندوز: `.venv\Scripts\activate`) و سپس `python -m pip install -r requirements.txt`. جایگزین بدون فعال‌سازی: `python -m flask --app app run` |
| `ModuleNotFoundError: No module named 'app'` هنگام `pytest` | از ریشهٔ مخزن و با `python -m pytest` اجرا کنید (پوشهٔ جاری را به `sys.path` اضافه می‌کند). `pytest.ini` هم `pythonpath = .` دارد، پس اجرای `pytest` از ریشه باید کار کند |
| `sqlite3.OperationalError: no such table: users` | پایگاه‌داده ساخته نشده است؛ `flask --app app init-db` و سپس `flask --app app seed-demo` |
| `Address already in use` / `Port 5000 is in use by another program` | پورت اشغال است (در macOS پورت ۵۰۰۰ را AirPlay می‌گیرد)؛ `flask --app app run --port 5001` |
| داده‌ها به‌هم‌ریخته یا مدل‌ها تغییر کرده‌اند | `flask --app app init-db --reset` همهٔ جدول‌ها و داده‌ها را پاک می‌کند و مدیر پیش‌فرض را بازمی‌سازد؛ سپس `flask --app app seed-demo` |
| صفحهٔ «درخواست نامعتبر» (کد ۴۰۰) هنگام ثبت فرم | توکن CSRF فرم معتبر نبوده است (معمولاً نشست منقضی شده یا فرم در تب قدیمی باز مانده)؛ صفحه را تازه‌سازی کنید و دوباره از `/login` شروع کنید |

## اعتبارها و مجوز

- پروژهٔ درسی برای **درس سیستم‌های پشتیبانی تصمیم (Decision Support Systems)**.
- مجوز (License) هنوز انتخاب و در مخزن اضافه نشده است؛ فایل `LICENSE` وجود ندارد. پیشنهاد: پیش از انتشار عمومی، مجوز مناسب (مثلاً MIT یا CC BY-NC برای کار درسی) انتخاب و اضافه شود.
- فونت Vazirmatn با مجوز SIL Open Font License در `app/static/fonts/` قرار دارد.

## آنچه تأیید شد و آنچه تأیید نشد

### تأییدشده (روی یک کپی تازه از مخزن در مسیر موقت، بدون دست‌زدن به پایگاه‌دادهٔ محلی)

- ساخت محیط مجازی، نصب `requirements.txt`، `flask --app app init-db`، دو بار `flask --app app seed-demo` (داده تکرار نشد)، `pytest -q` با ۱۹۹ تست موفق، `flask --app app run` و پاسخ‌های `200` برای `/login` و `302` برای `/`.
- `flask --app app routes` ۷۲ مسیر را نشان داد و جدول‌های این فایل از همان خروجی و از `app.url_map` ساخته شده‌اند.
- پیام «Address already in use» در اجرای سرور روی پورت اشغال و پیام `flask --app app --help` ثبت شد.
- پیام‌های خطای ورود، خروجی `seed-demo` و شمارش جدول‌ها پس از دو بار اجرا با اجرای واقعی بررسی شد.

### تأیید نشد

- **Windows و Linux:** همه‌چیز فقط روی macOS با Python 3.14.6 اجرا شد؛ دستورهای PowerShell/CMD از روی قرارداد Flask نوشته شده‌اند و اجرا نشده‌اند. Python 3.11 تا 3.13 هم آزموده نشد.
- **مرورگر گرافیکی:** رفتارهای وابسته به DOM واقعی (کشو و تله فوکوس، دیالوگ «ذخیره و خروج / نادیده گرفتن / ماندن»، `beforeunload`، دکمه‌های جابه‌جایی سؤال، شمارندهٔ «ن از m کلاس انتخاب شد»، چیدمان ۳۶۰px و ۶۴۰px) با ابزار خودکار اجرا نشد؛ قلاب‌های `data-*`، قرارداد JSON، مسیر بدون جاوااسکریپت و وضعیت‌های قفل با pytest پوشش دارند.
- **رندر نمودار Mermaid:** نحو نمودار با چشم بررسی شد، ولی در GitHub یا VS Code رندر و تست نشد.
- **فونت:** وجود فایل `Vazirmatn[wght].woff2` و اعلان `@font-face` بررسی شد، اما مجوز فونت از داخل مخزن خوانده نشد (مجوز SIL OFL از خود پروژهٔ Vazirmatn شناخته شده است).

### چیزهایی که در مخزن نیست

- فایل `LICENSE`.
- نسخه‌های قیدشده (pinned) در `requirements.txt`.
- مهاجرت پایگاه‌داده (Alembic یا اسکریپت SQL).
- شناسهٔ UUID و دستور `WITHOUT ROWID`.
- مسیر HTTP پاسخ‌دهی دانشجو، صفحهٔ نتایج استاد، نمودار، گزارش‌های مدیر/خروجی CSV، و هر کد استفاده‌کننده از `decision_rules` / `recommendation_logs` / `professor_weighted_average`.
- تست خودکار برای `professor_weighted_average` (هیچ آزمونی آن را صدا نمی‌زند).
- امکان ساخت حساب مدیر جدید از رابط کاربری (عمداً وجود ندارد).
- فایل `.DS_Store` در ریشهٔ مخزن هست و در `.gitignore` نیست (در حالی که `instance/` و `*.db` نادیده گرفته شده‌اند).
