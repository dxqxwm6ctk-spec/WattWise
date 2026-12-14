# نسخة أونلاين على Render

> مهم: العرض قدام الحكام **ما بحتاج إنترنت ولا Render**. العرض الأساسي بضل على اللابتوب:
> `python scripts/run_demo.py`. النسخة الأونلاين بس عشان تفرجي حدا المشروع من أي مكان.

- الرابط المباشر (السيرفر + اللوحة): https://wattwise-79dq.onrender.com/index.html
- صفحة الموبايل: https://wattwise-79dq.onrender.com/app.html
- النسخة على Netlify كمان بتحكي مع هذا السيرفر: https://wattwise-jo.netlify.app

## شو اللي بصير على Render؟

- Render بقرأ الملف `render.yaml` من المستودع (اسمه Blueprint).
- بنزّل المكتبات (`pip install -r requirements.txt`) وبشغّل `python scripts/cloud_start.py`.
- هذا السكربت بشغّل السيرفر والمحاكي (البيت + المبنى ١٠ غرف)، فاللوحة فيها بيانات **مصطنعة** حيّة.
- كل ما ينعمل push على `main`، Render بعيد النشر لحاله. **ما في داعي للابتوب يضل شغّال.**

## الخطوات (مرة وحدة بس، من المتصفح، بدون CLI)

1. افتح https://dashboard.render.com وادخل بـ **GitHub**.
2. افتح https://dashboard.render.com/blueprint/new
3. إذا طلب صلاحية GitHub، اسمحله يشوف المستودع `WattWise`.
4. اختار `WattWise`، واكتب أي اسم للـ Blueprint (مثلاً `wattwise`)، واضغط **Deploy Blueprint** (أو **Apply**).
5. استنى ٣ لـ ٥ دقايق. افتح الخدمة `wattwise`، فوق رح تلاقي رابط مثل
   `https://wattwise-xxxx.onrender.com`.
6. افتح الرابط وزيد عليه `/index.html`. لازم تشوف اللوحة والأرقام بتتحرك.

## الخطة المجانية: شو لازم تعرف

- **بنام:** إذا ما حدا فتح الموقع ١٥ دقيقة، بنام. أول زيارة بعدها بتوخذ تقريباً دقيقة لحتى يصحى.
  قبل ما تفرجي حدا، افتح الرابط قبلها بدقيقتين.
- **ما فيها disk:** ملف قاعدة البيانات بنمسح كل ما يصحى أو ينعاد النشر.
  عشان هيك بياناتك (الجداول، المؤقتات، الأجهزة، الهدف، السجل) بتنحفظ نسخة منها على **Supabase**
  وبترجع لحالها لما يصحى. الخطوات: `docs/deploy/supabase_ar.md`.

## Render CLI (اختياري)

مش لازم للنشر. بس إذا بدك تشوف الـ logs من PowerShell:

1. نزّل آخر نسخة Windows من https://github.com/render-oss/cli/releases
   (الملف اللي اسمه فيه `windows_amd64.zip`)، وفك الضغط، وحط `cli_...exe` باسم `render.exe`
   بمجلد مثل `D:\developer\tools`.
2. بـ PowerShell: `D:\developer\tools\render.exe login`
   بطبعلك رابط فيه كود وبفتح المتصفح. اضغط **Authorize** بصفحة Render.
3. بعدها: `render.exe services` و`render.exe logs`.

## إذا صار مشكلة

- **Build failed:** افتح الخدمة ← **Events** ← آخر deploy ← **Logs**، وابعتلي آخر ٢٠ سطر.
- **الموقع ما بفتح:** بالـ Logs لازم تشوف `WattWise backend is running on port ...` و`Simulators running`.

## ملاحظة أمان

الرابط عام: أي حدا معه الرابط بقدر يكبس موافقة/رفض على **المحاكاة** بس. لا توصل الـ ESP32 والريلاي الحقيقي على النسخة الأونلاين.

## ربط جهاز المختبر الحقيقي (ESP32) بالنسخة الأونلاين

النسخة الأونلاين بتقدر تستقبل قراءات الـESP32 الحقيقية وتتحكم باللمبة والمروحة، بس لازم **مفتاحين سرّيين**
عشان ما حدا غريب يلاقي الرابط ويطفي ويشغّل أجهزتك الحقيقية:

| المفتاح | وين بنحطه | شو بيعمل |
|---|---|---|
| `WATTWISE_DEVICE_KEY` | Render + `config.h` (`DEVICE_KEY`) | بس الـESP32 تبعك بيقدر يبعث قراءات المختبر |
| `WATTWISE_CONTROL_KEY` | Render + رابط اللوحة `?key=...` | بس انت بتقدر تطفي/تشغّل أجهزة المختبر من الويب |

القراءة (مشاهدة اللوحة) بتضل مفتوحة. المواقع المحاكاة (البيت والمبنى) ما بتحتاج مفتاح.

### الخطوات

1. **Render:** افتح الخدمة `wattwise` ثم **Environment** ثم **Add Environment Variable**، وزيد:
   - `WATTWISE_DEVICE_KEY` = نص عشوائي طويل (مثلاً ٢٠ حرف ورقم)
   - `WATTWISE_CONTROL_KEY` = نص عشوائي ثاني
   ثم **Save Changes** (بيعيد التشغيل لحاله). لا تحط المفاتيح بالكود ولا على GitHub.
2. **الـESP32:** بملف `firmware/wattwise/config.h`:
   ```c
   #define SERVER_URL "https://wattwise-79dq.onrender.com"
   #define DEVICE_KEY "نفس WATTWISE_DEVICE_KEY"
   ```
   وارفع `wattwise.ino` من جديد. الـESP32 لازم يكون على واي فاي **فيه إنترنت**.
3. **اللوحة:** افتح مرة وحدة من كل جهاز (لابتوب أو موبايل):
   `https://wattwise-79dq.onrender.com/index.html?site=lab&key=<WATTWISE_CONTROL_KEY>`
   الصفحة بتحفظ المفتاح وبتشيله من شريط العنوان. بعدها بتفتح عادي بدون `key`.

### انتبه

- السيرفر المجاني **بنام** بعد ١٥ دقيقة بدون زوار. بس طول ما الـESP32 شغّال وبيبعث كل ثانية، السيرفر بضل صاحي.
- إذا انقطع الإنترنت، الـESP32 بيرجّع الأجهزة لوضعها الطبيعي بعد ١٥ ثانية (fail-safe). هذا مقصود.
- **العرض قدام الحكام يضل على اللابتوب** (`http://<IP اللابتوب>:8000`) لأنه ما بيحتاج إنترنت. النسخة الأونلاين نسخة إضافية.
