<div dir="rtl">

# Gather

**Gather** היא אפליקציית ווב בעברית, מותאמת קודם כל לנייד, שמרכזת אירועי תרבות ופנאי בירושלים לגילי 20 עד 35. האירועים מוצגים ברשימה ועל מפה, ואפשר לסנן אותם. כל אחד יכול גם להעלות אירוע פרטי, שמתפרסם באתר אחרי אישור של חבר צוות.

הפרויקט נבנה במסגרת קורס "נתונים וטכנולוגיה בעסקים", כ-MVP.

## מה יש באפליקציה

- **רשימה ומפה:** אירועים קרובים מוצגים ברשימה ועל מפת Leaflet, עם סינון לפי תאריך ותג "חינם" לאירועים ללא תשלום.
- **דף אירוע:** כותרת, מועד, מקום, מחיר, קישור למקור וקישור לתשלום כשיש.
- **העלאת אירוע פרטי:** טופס ששומר את האירוע כטיוטה (`draft`). חבר צוות מאשר אותו ב-Neon, ורק אז הוא מופיע באתר.
- **איסוף אוטומטי:** pipeline שאוסף אירועים ממקורות ציבוריים, מאמת אותם מול טקסט המקור, מסיר כפילויות ומפרסם.

## מבנה הריפו

| תיקייה או קובץ | תוכן |
|---|---|
| [`frontend/`](frontend/) | האתר (HTML, CSS, JavaScript) והשרת שמגיש אותו |
| [`backend/`](backend/) | API, סכמת Neon ו-pipeline לאיסוף אירועים |
| [`UX UI/`](UX%20UI/) | עיצובים: מסכים (PNG), אבות טיפוס ב-HTML ומערכת העיצוב [`DESIGN.md`](UX%20UI/DESIGN.md) |
| [`CLAUDE.md`](CLAUDE.md) | הנחיות עבודה לפרויקט: מבנה, מודל נתונים וכללי אבטחה |

## טכנולוגיות

- **צד לקוח:** HTML, CSS ו-JavaScript רגילים, בלי שלב build, בלי npm ובלי framework. האתר בעברית ובכיוון RTL.
- **מפות:** Leaflet מ-CDN.
- **שרת:** Python (ספרייה סטנדרטית) מעל Neon Data API, עם Row Level Security.
- **פריסה:** שני שירותים ב-Railway: `frontend` ו-`backend`.
- **Pipeline:** Python עם הספרייה הסטנדרטית בלבד.

## הרצה מקומית

```bash
python backend/server.py    # מגדירים ALLOWED_ORIGINS=http://localhost:8765
python frontend/server.py
```

אחר כך פותחים את <http://localhost:8765>. בלי משתני הסביבה של Neon האתר רץ ב**מצב הדגמה**: האירועים נקראים מ-`backend/data/events.json`, וטפסים לא נשמרים.

## חיבור ל-Neon

1. יוצרים פרויקט Neon, ומפעילים בו Neon Auth ו-Data API (בלי default grants).
2. מריצים את `backend/neon/schema.sql`.
3. מגדירים לשירות `backend` את `NEON_DATA_API_URL`, `NEON_AUTH_URL` ו-`ALLOWED_ORIGINS` (כתובת ה-frontend), ולשירות `frontend` את `API_URL` ו-`NEON_AUTH_URL`. מוסיפים את כתובת ה-frontend ל-trusted domains ב-Neon Auth.

**אישור אירוע פרטי:** ב-Neon Console, בעמוד Tables, משנים את `status` מ-`draft` ל-`active`. הודעות מטופס "צרו קשר" נמצאות בטבלה `contact_messages`.

**ניסוח אחיד:** בריצה היומית Claude מנסח מחדש את התיאור של טיוטות פרטיות (`backend/pipeline/polish.py`). הנוסח החדש נמצא ב-`description` והמקור ב-`original_description`. לפני האישור משווים בין השניים; אם הנוסח לא טוב, מחזירים את המקור ל-`description`. לפני ההפעלה הראשונה מריצים את `backend/neon/schema.sql` כדי להוסיף את העמודה.

### התראה במייל על הודעות "צרו קשר"

לא חובה. ההודעות נשמרות ב-Neon בכל מקרה.

1. מתחברים ל-Google בחשבון של האפליקציה, נכנסים ל-[script.google.com](https://script.google.com) ופותחים פרויקט חדש.
2. מחליפים את הקוד בתוכן של `backend/email/contact-mail.gs` ושומרים.
3. ב-Project Settings, תחת Script Properties, מוסיפים מאפיין בשם `SECRET` עם מחרוזת אקראית ארוכה.
4. בעורך בוחרים בפונקציה `test`, לוחצים Run ומאשרים את ההרשאה. אמור להגיע מייל בדיקה.
5. Deploy → New deployment → Web app, עם Execute as: **Me** ו-Who has access: **Anyone**. מעתיקים את הכתובת שמסתיימת ב-`/exec`.
6. ב-Railway, בשירות `backend` של `production`, מוסיפים `CONTACT_WEBHOOK_URL` (הכתובת) ו-`CONTACT_WEBHOOK_SECRET` (אותה מחרוזת).

לא מכניסים את הכתובת או את המחרוזת לקוד. חשבון Google פרטי שולח עד 100 מיילים ביום.

## איסוף אירועים

מריצים משורש הריפו:

1. `python backend/pipeline/run.py fetch` - מוריד את דפי המקורות (כ-20 דקות, לפי robots.txt).
2. `/collect` ב-Claude Code - מחלץ אירועים מהדפים שהשתנו.
3. `python backend/pipeline/run.py finish` - מאמת מול טקסט המקור ומפרסם את מה שעבר. השאר ממתין ב-`backend/pipeline/out/review-<date>.json`, ואחרי תיקון מפרסמים עם `python backend/pipeline/publish.py <הקובץ>`.

כדי לפרסם ל-Neon מגדירים `DATABASE_URL` בסביבה או ב-`backend/pipeline/.env` (לא נכנס ל-git). בלעדיו מתעדכן `events.json` בלבד. `make_sample.py` מוסיף אירועי דוגמה, ו-`--clear` מסיר אותם.

### סריקה מ-GitHub (יומית וידנית)

הסריקה רצה כל יום ב-08:00 (שעון ישראל), ואפשר להריץ אותה גם ידנית: ב-Actions בוחרים **סריקת אירועים** ולוחצים **Run workflow**. בריצה יומית מחולצים רק מקורות שהדף שלהם השתנה; בימי ראשון ובהרצה ידנית מחולצים כולם. הריצה מורידה את המקורות, מחלצת אירועים, בודקת אותם ו**מפרסמת ל-Neon** את מה שעבר. אירועים שדורשים בדיקה לא מתפרסמים: מורידים את קובץ ה-`review` מעמוד הריצה. אירוע שהצוות החזיר ל-`draft` או סימן `cancelled` לא חוזר לאתר בסריקה הבאה.

נדרשים שני secrets בריפו (Settings → Secrets and variables → Actions), שרק בעל הריפו יכול להוסיף:

- `DATABASE_URL` - connection string של ענף `production` ב-Neon (מה שהאתר החי קורא).
- `CLAUDE_CODE_OAUTH_TOKEN` (מ-`claude setup-token`, על חשבון המנוי) או `ANTHROPIC_API_KEY` (בתשלום לפי שימוש).

כל ריצה של כל חבר צוות משתמשת בהם.

## אבטחה

- מבקרים קוראים רק אירועים פעילים, ואף פעם לא את פרטי הקשר של מי שהעלה אירוע.
- פרסום אירוע דורש התחברות, ונשמר כטיוטה בלבד. הודעות קשר אפשר לשלוח בלי חשבון. אין הרשאת עריכה או מחיקה.
- `DATABASE_URL` משמש רק את `publish.py`: מהמחשב המקומי, או מ-GitHub Actions כ-secret. **אסור** להכניס אותו לקוד או לשירותים ב-Railway.

## ענפים

- `main` - הגרסה היציבה.
- `dev` - עבודה שוטפת. שינויים עוברים ל-`main` אחרי בדיקה.

</div>

## מקומות מוכרים

הרשימה נערכת ב-`backend/data/venues.json`. כל פרסום ל-Neon מעתיק אותה לטבלה `venues`, והאתר קורא ממנה (ואם הטבלה חסרה, מהקובץ). לא עורכים את הטבלה ישירות ב-Console. מקום שנמחק מהקובץ צריך למחוק גם מהטבלה.
