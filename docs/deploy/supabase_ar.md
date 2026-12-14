# حفظ البيانات على Supabase (للنسخة الأونلاين بس)

## ليش؟

Render المجاني ما فيه disk. كل ما السيرفر ينام (١٥ دقيقة بدون زوار) أو ينعاد النشر،
ملف قاعدة البيانات بنمسح، فالجدول اللي عملته بروح.
الحل: السيرفر ببعت نسخة من بياناتك لـ Supabase كل ٢٠ ثانية، ولما يصحى برجّعها.

المشروع على Supabase: `jrxcxypnytgbrzosaleq` (الجدول اسمه `wattwise_backup`، وهو موجود وجاهز).

## الخطوة ١: جيب المفتاح السري من Supabase

1. افتح https://supabase.com/dashboard/project/jrxcxypnytgbrzosaleq/settings/api-keys
2. تحت **Secret keys** انسخ المفتاح (بيبلش بـ `sb_secret_...`).
   إذا ما في، اضغط **Create new secret key**.
   (إذا عندك بس المفاتيح القديمة: خذ `service_role` من تبويب **Legacy API keys**.)
3. **هذا المفتاح سرّي:** لا تبعته بالشات، ولا تحطه بالكود أو GitHub. بس على Render.

## الخطوة ٢: حطه على Render

1. افتح خدمة `wattwise` على https://dashboard.render.com ← **Environment**.
2. اضغط **Add Environment Variable** وزيد اثنين:
   - `SUPABASE_URL` = `https://jrxcxypnytgbrzosaleq.supabase.co`
   - `SUPABASE_SECRET_KEY` = المفتاح اللي نسخته
3. اضغط **Save Changes**. Render بعيد التشغيل لحاله (دقيقة أو اثنتين).

## الخطوة ٣: تأكد إنه شغّال

1. افتح `https://wattwise-79dq.onrender.com/api/health`
2. لازم تشوف `"backup": {"enabled": true, ...}` وبعد ٢٠ ثانية `last_push_ts` فيه رقم و`last_error` = `null`.
3. التجربة الحقيقية: اعمل جدول من التطبيق، استنى دقيقة، وبعدين من Render اضغط
   **Manual Deploy ← Restart service**. لما يرجع، الجدول لازم يكون موجود.

إذا `last_error` فيه كلام، ابعتلي اياه (بدون المفتاح).

## الخطوة ٤: خلّي Supabase صاحي (GitHub Action)

Supabase المجاني بوقّف المشروع (pause) إذا ضل ٧ أيام بدون أي طلب.
الملف `.github/workflows/supabase-keepalive.yml` ببعت طلب صغير **كل يوم** (الساعة ١٢:١٧ بتوقيت عمّان).
المستودع عام، فـ GitHub Actions ببلاش.

1. من Supabase نفس صفحة المفاتيح، انسخ **Publishable key** (بيبلش بـ `sb_publishable_...`، أو `anon` القديم).
   هذا المفتاح العام، مش السري.
2. على GitHub: المستودع ← **Settings** ← **Secrets and variables** ← **Actions** ← **New repository secret**:
   - `SUPABASE_URL` = `https://jrxcxypnytgbrzosaleq.supabase.co`
   - `SUPABASE_PUBLISHABLE_KEY` = المفتاح العام
3. جرّبه: تبويب **Actions** ← **Supabase keep-alive** ← **Run workflow**. لازم يطلع ✅ أخضر.

ملاحظات:
- الجدولة اليومية بتشتغل بس من فرع `main` (بعد ما ندمج التعديل).
- إذا فشل الطلب، GitHub ببعتلك إيميل، فبتعرف بدري.
- GitHub بوقّف الجدولة إذا المستودع ضل ٦٠ يوم بدون أي commit. إذا صار هيك، بس اضغط **Enable workflow**.

## شو اللي بنحفظ وشو لا؟

| بنحفظ | ما بنحفظ |
|---|---|
| الجداول، المؤقتات، الأجهزة وحالتها، الغرف، الهدف، الموافقات، سجل القرارات (آخر ٢٠٠٠)، التنبيهات، المحادثات، بصمات الأجهزة، إعدادات النظام وعدّاد صرف Claude | قراءات العداد والحساسات كل ثانية (مصطنعة وكثيرة، والمحاكي بعبّيها من جديد خلال ثواني) |

على اللابتوب (عرض الحكام) ما في داعي لـ Supabase: البيانات بتضل بملف `wattwise.db` وكل شي بشتغل بدون إنترنت.
