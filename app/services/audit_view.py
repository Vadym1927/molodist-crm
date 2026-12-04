"""Журнал дій зрозумілою мовою: опис кожної дії, обʼєкт з посиланням і розшифровані деталі.
Тільки відображення — самі записи AuditLog не змінюються."""
from __future__ import annotations

import json

AREAS = {
    "access": "Права доступу", "accrual_article": "Фінанси", "ads": "Реклама", "amort": "Амортизація", "api": "API", "api_key": "API-ключі",
    "appeal": "Звернення", "appointment": "Записи", "appointments": "Записи", "backup": "Резервні копії", "booking": "Онлайн-запис",
    "bot": "Бот пацієнтів", "calendar": "Календар", "call": "Дзвінки", "campaign": "Розсилки", "cashbox": "Каси й рахунки",
    "cashflow": "Рух грошей", "channels": "Канали повідомлень", "chats": "Чати", "cleverbox": "CleverBox", "competitors": "Конкуренти",
    "consign": "Реалізація постачальника", "cosmetics": "Косметика", "delete": "Видалення", "deye": "Сонячна станція Deye",
    "dk": "Дисконтні картки", "equipment": "Техобслуговування апаратів", "docs_archive": "Архів документів", "dropbox": "Dropbox", "email": "Пошта", "expiry": "Терміни придатності",
    "export": "Експорт", "file": "Файли", "files": "Файли", "fin": "Фінанси", "finance": "Фінанси", "finops": "Фіноперації",
    "fiscal": "Фіскалізація (РРО)", "fop": "ФОП", "ga4": "Google Analytics", "gbp": "Google-профіль", "gifts": "Сертифікати й абонементи",
    "google_ads": "Google Ads", "import": "Імпорт", "invoice": "Накладні", "keys": "Ключі сервісів", "kpi": "KPI", "login": "Вхід",
    "loyalty": "Програма лояльності", "m360": "Молодість 360", "mapping": "Зіставлення", "medcard": "Медкартка", "meta_ads": "Реклама Meta",
    "migrate": "Перенесення з CleverBox", "mono": "monobank", "online": "Онлайн-запис", "ops": "Агент OpenClaw", "patient": "Пацієнти",
    "patients": "Пацієнти", "paycal": "Платіжний календар", "paylink": "Посилання на оплату", "payreq": "Рахунки на оплату",
    "payslip": "Розрахункові листи", "paysys": "Платіжні системи", "plan": "Бюті-плани", "positions": "Посади", "price_cats": "Прайс",
    "prices": "Ціни", "pricing": "Планування цін", "product": "Товари", "products": "Товари", "reply_templates": "Шаблони відповідей",
    "reports": "Звіти", "review": "Відгуки", "reviews": "Відгуки", "roles": "Ролі", "salary_plan": "План зарплат", "sale": "Продажі",
    "schedule": "Графік роботи", "script": "Скрипти адмінів", "service": "Послуги", "service_pricing": "Ціни послуг", "settings": "Налаштування",
    "shift": "Зміна", "shop": "Магазин", "short_expiry": "Короткі терміни", "site": "Сайт", "site_leads": "Заявки з сайту",
    "specialist": "Співробітники", "specialists": "Співробітники", "staff_fields": "Поля співробітників", "stock": "Склад",
    "supplier": "Постачальники", "sync": "Синхронізація", "task": "Задачі", "techcard": "Техкарти", "techcards_import_cb": "Техкарти",
    "telephony": "Телефонія", "user": "Користувачі", "visit": "Візити", "visits": "Візити", "warehouses": "Склади", "webhook": "Вебхуки",
    "work_mode": "Режим роботи", "visit_note": "Візити", "sale_": "Продажі",
}

WORDS = {
    "access.ui": "Змінено видимість розділів і кнопок для ролей", "accrual_article.save": "Збережено статтю нарахувань",
    "ads.analyze": "Запущено аналіз реклами", "ads.change.": "Змінено рекламу", "ads.change.bulk": "Масова зміна реклами",
    "ads.change.edit": "Відредаговано зміну в рекламі", "ads.change.new": "Додано зміну в рекламі",
    "amort.accrue": "Нараховано амортизацію за півмісяць", "amort.asset": "Змінено апарат / розхідник в амортизації",
    "amort.expense": "Записано витрату з фонду амортизації", "amort.operational": "Змінено операційну частину фонду",
    "amort.pay": "Погашено амортизацію на фонд", "amort.replace": "Замінено розхідник (новий ресурс)", "amort.setup": "Налаштовано амортизацію",
    "amort.txn_delete": "Видалено рух фонду амортизації",
    "api.blocked": "API: доступ заблоковано", "api.doc.attach": "API: прикріплено документ", "api.export.report": "API: вивантажено звіт",
    "api.import": "API: імпорт даних", "api.patient.": "API: дія з пацієнтом", "api.patient.update": "API: оновлено пацієнта",
    "api.plan.create": "API: створено бюті-план", "api.plan.update": "API: оновлено бюті-план", "api.plan.upload": "API: завантажено PDF плану",
    "api.sync": "API: синхронізація", "api_key.create": "Створено API-ключ", "api_key.revoke": "Відкликано API-ключ",
    "appeal.api": "Звернення надійшло через API", "appeal.create": "Створено звернення", "appeal.delete": "Видалено звернення",
    "appeal.edit": "Відредаговано звернення", "appeal.ignore": "Контакт виключено зі звернень", "appeal.merge": "Обʼєднано звернення",
    "appeal.patient": "Звернення привʼязано до пацієнта", "appeal.repeat": "Повторне звернення", "appeal.status": "Змінено статус звернення",
    "appeal.supplier": "Звернення привʼязано до постачальника",
    "appointment.adopt_cb": "Запис з CleverBox перенесено в CRM", "appointment.cb_reconcile": "Звірено записи з CleverBox", "appointment.cb_import": "Перенесено записи з CleverBox",
    "appointment.save": "Створено / змінено запис", "appointment.status": "Змінено статус запису",
    "appointments.moved_fix": "Виправлено перенесені записи", "backup.create": "Зроблено резервну копію", "backup.download": "Завантажено резервну копію",
    "booking.create": "Пацієнт записався онлайн", "bot.file": "Бот: надіслано файл", "bot.link": "Пацієнт привʼязав бота",
    "bot.message": "Бот: надіслано повідомлення", "bot.order": "Бот: замовлення", "bot.subscribe": "Пацієнт підписався в боті",
    "bot.test": "Бот: тестове повідомлення", "bot.unlink": "Пацієнт відвʼязав бота", "bot.unsubscribe": "Пацієнт відписався в боті",
    "calendar.block": "Заблоковано час у календарі", "calendar.unblock": "Знято блокування часу в календарі",
    "call.ai_agent": "Дзвінок оцінено AI-агентом", "call.ai_requeue": "Дзвінок повернуто на AI-оцінку", "call.manual_score": "Дзвінок оцінено вручну",
    "campaign.cancel": "Скасовано розсилку", "campaign.create": "Створено розсилку", "campaign.launch": "Запущено розсилку",
    "campaign.schedule": "Заплановано розсилку", "campaign.test": "Тестова розсилка",
    "cashbox.delete": "Видалено касу / рахунок", "cashbox.restore": "Відновлено касу / рахунок", "cashbox.save": "Збережено касу / рахунок",
    "cashflow.cleverbox": "Рух грошей підтягнуто з CleverBox", "cashflow.import": "Імпортовано рух грошей", "cashflow.opening": "Задано стартові залишки кас",
    "channels.add": "Додано канал повідомлень", "channels.delete": "Видалено канал повідомлень", "channels.meta_subscribe": "Підписано канал Meta",
    "channels.replies": "Змінено автовідповіді каналу", "channels.save": "Збережено канал повідомлень", "channels.sending": "Змінено відправку з каналу",
    "chats.close": "Закрито чат", "chats.patient": "Чат привʼязано до пацієнта", "chats.reply": "Відповідь у чаті",
    "cleverbox.auto_sync": "Автосинхронізація з CleverBox", "cleverbox.calendar_sync": "Синхронізовано календар CleverBox",
    "cleverbox.sync.manual": "Ручна синхронізація з CleverBox", "cleverbox.token_rejected": "CleverBox відхилив токен",
    "cleverbox.token_saved": "Збережено токен CleverBox", "cleverbox.webhooks.subscribe": "Підписано вебхуки CleverBox",
    "competitors.refresh": "Оновлено дані конкурентів",
    "consign.act_compare": "Звірено акт реалізації з постачальником", "consign.debt": "Змінено борг постачальнику (реалізація)",
    "consign.lot_cost": "Змінено ціну партії реалізації", "consign.lot_delete": "Видалено партію реалізації", "consign.lot_sell": "Продаж з партії реалізації",
    "consign.lot_writeoff": "Списано з партії реалізації", "consign.pay": "Оплата постачальнику за реалізацію", "consign.pay_cancel": "Скасовано оплату за реалізацію",
    "consign.report": "Сформовано звіт про реалізацію", "consign.report_cancel": "Скасовано звіт про реалізацію",
    "cosmetics.pack_fix": "Виправлено фасування косметики", "delete.denied": "Відмовлено у видаленні (невірний пароль)",
    "deye.day": "Сонячна станція: дані за день", "deye.import": "Сонячна станція: імпорт даних", "deye.settings": "Сонячна станція: налаштування",
    "deye.sync": "Сонячна станція: синхронізація", "deye.tariff": "Сонячна станція: тариф",
    "dk.import": "Імпортовано дисконтні картки", "dk.import_qr": "Імпортовано QR дисконтних карток", "dk.refund": "Повернення по дисконтній картці",
    "dk.revoke": "Анульовано дисконтну картку", "docs_archive.apply": "Архів документів: застосовано", "docs_archive.dedupe": "Архів документів: прибрано дублі",
    "docs_archive.fix_dates": "Архів документів: виправлено дати", "docs_archive.scan": "Архів документів: проскановано",
    "dropbox.backup_now": "Копія в Dropbox зараз", "dropbox.connect_start": "Почато підключення Dropbox", "dropbox.connected": "Підключено Dropbox",
    "dropbox.disconnect": "Відключено Dropbox", "dropbox.password": "Змінено пароль архіву Dropbox",
    "email.settings": "Змінено налаштування пошти", "email.test": "Тестовий лист", "expiry.notify": "Сповіщення про терміни придатності",
    "expiry.writeoff_draft": "Чернетка списання простроченого", "export.files": "Вивантажено файли", "export.report": "Вивантажено звіт",
    "file.assign": "Файл привʼязано", "file.delete": "Видалено файл", "files.category": "Змінено категорію файлу",
    "fin.article_delete": "Видалено статтю витрат", "fin.article_save": "Збережено статтю витрат", "fin.op_add": "Додано фіноперацію",
    "fin.op_article": "Змінено статтю фіноперації", "fin.op_delete": "Видалено фіноперацію", "fin.op_no_fee": "Позначено «без комісії банку»",
    "fin.op_storno": "Сторновано фіноперацію", "fin.payroll_doc": "Створено документ нарахування зарплати",
    "fin.payroll_doc_delete": "Видалено документ нарахування зарплати", "fin.payroll_doc_post": "Проведено документ нарахування зарплати",
    "fin.payroll_start": "Змінено місяць старту розрахунку зарплат", "fin.salary_adj_delete": "Видалено коригування зарплати",
    "fin.salary_rule": "Змінено правило зарплати", "finance.fop_schedule": "Змінено графік ФОП", "finance.oper_fund_targets": "Змінено норми операційних фондів",
    "finops.import_cb_web": "Фіноперації підтягнуто з CleverBox",
    "fiscal.cfg": "Налаштування фіскалізації", "fiscal.close_shift": "Закрито касову зміну", "fiscal.rro_delete": "Видалено РРО",
    "fiscal.rro_off": "Вимкнено РРО", "fiscal.rro_save": "Збережено РРО", "fiscal.send_cfg": "Налаштовано відправку чеків", "fiscal.terminals": "Налаштовано термінали",
    "fop.connect": "Підключено ФОП", "fop.disconnect": "Відключено ФОП", "fop.import": "Імпорт даних ФОП", "fop.limit": "Змінено ліміт ФОП", "fop.sync": "Синхронізовано ФОП",
    "ga4.settings": "Налаштування Google Analytics", "ga4.sync": "Синхронізовано Google Analytics",
    "gbp.client": "Налаштовано доступ до Google-профілю", "gbp.connect": "Підключено Google-профіль", "gbp.description": "Змінено опис у Google-профілі",
    "gbp.disconnect": "Відключено Google-профіль", "gbp.reply": "Відповідь на відгук у Google",
    "gifts.import": "Імпортовано сертифікати", "gifts.package": "Змінено пакет / абонемент", "gifts.settings": "Налаштування сертифікатів",
    "gifts.type_save": "Збережено шаблон сертифіката",
    "google_ads.offline": "Google Ads: передано офлайн-конверсії", "google_ads.ringostat_utm": "Google Ads: UTM з Ringostat",
    "google_ads.settings": "Google Ads: налаштування", "google_ads.topup": "Google Ads: поповнення",
    "import.pdf_zip": "Імпортовано архів PDF планів", "import.table": "Імпортовано таблицю", "invoice.agent": "Накладну розпізнав агент",
    "keys.ai": "Змінено ключ AI", "keys.ai_engine": "Змінено AI-модель", "keys.shop": "Змінено ключі магазину",
    "kpi.premium": "Нараховано премію KPI", "kpi.settings": "Змінено цілі KPI",
    "login.2fa_failed": "Невірний код підтвердження входу", "login.2fa_ok": "Вхід підтверджено кодом", "login.2fa_send_failed": "Не вдалося надіслати код входу",
    "login.2fa_sent": "Надіслано код входу", "login.blocked": "Вхід заблоковано (забагато спроб)", "login.failed": "Невдала спроба входу",
    "loyalty.discount": "Збережено знижку", "loyalty.discount_delete": "Видалено знижку", "loyalty.import": "Імпорт лояльності",
    "loyalty.import_discounts": "Імпортовано знижки", "loyalty.manual": "Ручне нарахування бонусів", "loyalty.personal": "Змінено персональну знижку",
    "loyalty.personal_import_cb": "Персональні знижки з CleverBox", "loyalty.personal_list": "Змінено список персональних знижок",
    "loyalty.settings": "Налаштування лояльності", "m360.cleanup": "Очищено дані «Молодість 360»", "mapping.update": "Оновлено зіставлення",
    "medcard.allergens": "Змінено довідник алергенів", "medcard.analysis_tpl": "Змінено шаблон аналізів", "medcard.files": "Файли медкартки",
    "medcard.form_save": "Збережено форму медкартки", "medcard.forms_import": "Імпортовано форми медкартки", "medcard.import": "Імпорт медкарток",
    "medcard.import_key": "Ключ імпорту медкарток", "medcard.print": "Надруковано медкартку", "medcard.print_settings": "Налаштування друку медкартки",
    "medcard.record_add": "Додано запис у медкартку", "medcard.record_delete": "Видалено запис з медкартки", "medcard.summary": "Оновлено підсумок медкартки",
    "medcard.vaccines": "Змінено щеплення", "meta_ads.settings": "Налаштування реклами Meta",
    "migrate.cb_visits": "Перенесено візити з CleverBox", "migrate.cleverbox": "Перенесення з CleverBox",
    "mono.connect": "Підключено monobank", "mono.corp_probe": "Перевірено monobank Corporate", "mono.disconnect": "Відключено monobank",
    "mono.history": "Завантажено історію monobank", "mono.recheck_weak": "Перевірено сумнівні платежі monobank", "mono.txn": "Рознесено платіж monobank",
    "online.booking": "Онлайн-запис", "online.cancel": "Пацієнт скасував онлайн-запис", "online.preview_key": "Ключ перегляду онлайн-запису",
    "online.services": "Змінено послуги онлайн-запису", "online.settings": "Налаштування онлайн-запису",
    "ops.create": "Створено задачу агенту", "ops.result": "Агент повернув результат",
    "patient.avatar": "Змінено фото пацієнта", "patient.cb_sync": "Пацієнта оновлено з CleverBox", "patient.create": "Створено пацієнта",
    "patient.create_from_call": "Пацієнта створено з дзвінка", "patient.create_manual": "Пацієнта створено вручну", "patient.create_test": "Створено тестового пацієнта",
    "patient.mark": "Позначено пацієнта", "patient.merge": "Обʼєднано пацієнтів", "patient.optout": "Пацієнт відмовився від розсилок",
    "patient.sub_delete": "Видалено абонемент пацієнта", "patient.sub_save": "Збережено абонемент пацієнта",
    "patients.name_order": "Змінено порядок ПІБ", "patients.photos_import_cb": "Фото пацієнтів з CleverBox",
    "paycal.copy": "Скопійовано платіж календаря", "paycal.income_plan": "Змінено план приходу", "paycal.item_add": "Додано платіж у календар",
    "paycal.item_delete": "Видалено платіж з календаря", "paycal.move": "Перенесено платіж на іншу дату", "paycal.plan_save": "Збережено регулярний платіж",
    "paylink.cancel": "Скасовано посилання на оплату", "paylink.create": "Створено посилання на оплату", "paylink.send": "Надіслано посилання на оплату",
    "payreq.approve": "Погоджено рахунок на оплату", "payreq.create": "Додано рахунок на оплату", "payreq.reject": "Відхилено рахунок на оплату",
    "payreq.settings": "Налаштування рахунків на оплату", "payslip.send": "Надіслано розрахунковий лист",
    "paysys.account_delete": "Видалено рахунок платіжної системи", "paysys.account_save": "Збережено рахунок платіжної системи",
    "paysys.default": "Змінено платіжну систему за замовчуванням", "paysys.save": "Збережено платіжну систему",
    "plan.delete": "Видалено бюті-план", "plan.pdf": "Сформовано PDF плану", "plan.update": "Оновлено бюті-план", "plan.upload": "Завантажено бюті-план (PDF)",
    "positions.delete": "Видалено посаду", "positions.save": "Збережено посаду", "price_cats.save": "Збережено категорії прайсу",
    "prices.accept": "Прийнято нові ціни", "prices.rule": "Змінено правило цін", "prices.settings": "Налаштування цін",
    "pricing.price_apply": "Застосовано нову ціну продажу", "pricing.price_undo": "Відкат ціни продажу", "pricing.price_upload": "Завантажено прайс постачальника",
    "pricing.rates": "Змінено курси валют", "pricing.restore": "Відновлено ціни", "pricing.sale_bulk": "Масова зміна цін продажу",
    "pricing.sale_price": "Змінено ціну продажу", "pricing.save": "Збережено планування ціни",
    "product.bulk": "Масова зміна товарів", "product.create": "Створено товар", "product.file_delete": "Видалено фото / файл товару",
    "product.files_upload": "Завантажено фото / файли товару", "product.files_url": "Фото товару за посиланням", "product.photo_style": "Змінено стиль фото товару",
    "product.purchase": "Збережено закупівлю товару", "product.purchase_delete": "Видалено закупівлю товару", "product.site": "Змінено показ товару на сайті",
    "product.update": "Оновлено товар", "products.export": "Вивантажено товари", "products.files_import_cb": "Фото товарів з CleverBox",
    "products.import": "Імпортовано товари", "products.import_turnover": "Імпортовано оборот товарів", "products.labels": "Надруковано / змінено цінники",
    "reply_templates.save": "Збережено шаблон відповіді", "reports.export": "Вивантажено звіт", "reports.pnlm_import": "Імпортовано P&L",
    "reports.pnlm_plan": "Змінено план P&L", "review.sent": "Надіслано запит на відгук", "reviews.import": "Імпортовано відгуки", "reviews.settings": "Налаштування відгуків",
    "roles.delete": "Видалено роль", "roles.reset": "Скинуто права ролі", "roles.save": "Збережено права ролі",
    "salary_plan.copy": "Скопійовано план зарплат", "salary_plan.delete": "Видалено план зарплат", "salary_plan.save": "Збережено план зарплат",
    "sale.archive": "Чек перенесено в архів", "sale.fiscal_relink": "Перепривʼязано фіскальний чек", "sale.fiscal_return": "Фіскальне повернення",
    "sale.send_receipt": "Надіслано чек пацієнту", "sale.terminal_fail": "Оплата терміналом не пройшла", "sale.terminal_paid": "Оплачено терміналом",
    "sale.terminal_start": "Почато оплату терміналом", "sale.to_topup": "Чек перетворено на поповнення",
    "schedule.bulk": "Масова зміна графіка", "schedule.cell": "Змінено зміну в графіку", "schedule.clear": "Очищено графік", "schedule.copy": "Скопійовано графік",
    "script.note": "Нотатка до скрипту", "script.update": "Оновлено скрипт", "service.card": "Змінено картку послуги", "service.save": "Збережено послугу",
    "service_pricing.cfg": "Налаштування цін послуг", "service_pricing.export": "Вивантажено ціни послуг", "service_pricing.restore": "Відновлено ціни послуг",
    "service_pricing.save": "Збережено ціну послуги", "service_pricing.version": "Збережено версію цін послуг",
    "settings.appeals": "Налаштування звернень", "settings.booking_sources": "Джерела записів", "settings.calendar_patient_fields": "Поля пацієнта в календарі",
    "settings.care_bot": "Налаштування бота догляду", "settings.clients_columns": "Колонки списку пацієнтів", "settings.cosmetics_pct": "Відсоток лікарям з косметики",
    "settings.general": "Загальні налаштування", "settings.hours": "Години роботи", "settings.location": "Адреса й локація", "settings.login_2fa": "Налаштування входу з кодом",
    "settings.mono_parts": "Налаштування «Покупки частинами»", "settings.patient_groups": "Групи пацієнтів", "settings.patient_tags": "Мітки пацієнтів",
    "settings.plan_doctors": "Лікарі бюті-планів", "settings.reports": "Налаштування звітів", "settings.shared_materials": "Спільні матеріали",
    "settings.shift_required": "Обовʼязкова зміна", "settings.shop": "Налаштування магазину", "settings.shop_integrations": "Інтеграції магазину",
    "settings.shop_reviews": "Відгуки магазину", "settings.tg_ingest": "Telegram-групи для збору", "settings.tg_ingest_remove": "Прибрано Telegram-групу",
    "settings.tg_notify": "Сповіщення в Telegram", "settings.tg_notify_custom": "Власне сповіщення в Telegram", "settings.visit_statuses": "Статуси візитів",
    "shift.close": "Закрито зміну", "shift.open": "Відкрито зміну",
    "shop.bulk": "Масова зміна в магазині", "shop.cart": "Кошик магазину", "shop.cart.order": "Оформлено замовлення з кошика", "shop.cat": "Змінено категорію магазину",
    "shop.crawl": "Оновлено каталог магазину", "shop.order.hide": "Приховано замовлення", "shop.order_cod": "Замовлення з накладеним платежем",
    "shop.order_new": "Нове замовлення магазину", "shop.order_parts": "Замовлення частинами", "shop.order_paylink": "Посилання на оплату замовлення",
    "shop.order_sale": "Замовлення проведено як продаж", "shop.order_status": "Змінено статус замовлення", "shop.orders_sync": "Синхронізовано замовлення",
    "shop.promo": "Змінено промокод / акцію", "shop.review": "Відгук у магазині", "shop.sms_test": "Тестове SMS магазину",
    "short_expiry.save": "Збережено короткий термін", "site.ig_assets": "Матеріали Instagram для сайту", "site.media": "Медіа сайту",
    "site.settings": "Налаштування сайту", "site.tilda": "Архів Tilda для сайту", "site.upload_key": "Ключ завантаження сайту",
    "site_leads.settings": "Налаштування заявок з сайту", "specialist.avatar": "Змінено фото співробітника", "specialist.avatar_delete": "Видалено фото співробітника",
    "specialist.chief": "Призначено головного лікаря", "specialist.fire": "Звільнено співробітника", "specialists.sync": "Синхронізовано співробітників",
    "staff_fields.delete": "Видалено поле співробітника", "staff_fields.save": "Збережено поле співробітника",
    "stock.archive": "Документ складу перенесено в архів", "stock.balances_import": "Імпортовано залишки", "stock.balances_reconcile": "Звірено залишки",
    "stock.batch": "Змінено партію", "stock.batches_manual": "Ручні партії", "stock.no_pay": "Поставка без оплати (подарунок)", "stock.cancel": "Скасовано документ складу", "stock.consign": "Позначено «під реалізацію»",
    "stock.create": "Створено документ складу", "stock.drugs_order": "Сформовано замовлення препаратів", "stock.edit": "Змінено документ складу",
    "stock.file_delete": "Видалено файл документа", "stock.files": "Прикріплено файли до документа", "stock.invoice_free": "Накладну звільнено від оплати",
    "stock.invoice_paid": "Накладну позначено оплаченою", "stock.invoice_settle": "Закрито оплату накладної", "stock.invoices_import": "Імпортовано накладні",
    "stock.min_stock": "Змінено мінімальний залишок", "stock.norm_add": "Додано норму списання", "stock.order_build": "Сформовано замовлення постачальнику",
    "stock.pay": "Оплата постачальнику", "stock.pay_mono": "Платіж monobank рознесено на накладну", "stock.pay_unassign": "Відвʼязано платіж від накладної",
    "stock.post": "Проведено документ складу", "stock.quick_doc": "Швидко створено документ складу", "stock.receive": "Прийнято товар",
    "stock.recognize": "Розпізнано накладну", "stock.recognize_queue": "Накладну поставлено на розпізнавання",
    "stock.reconcile_inventory": "Звірка інвентаризації", "stock.reconcile_refresh": "Оновлено звірку", "stock.reconcile_upload": "Завантажено файл звірки",
    "stock.reopen": "Документ складу повернуто в чернетку", "stock.restore": "Відновлено документ з архіву", "stock.send": "Документ надіслано",
    "stock.service_cost": "Змінено собівартість послуги", "stock.snapshot_cb": "Знімок залишків CleverBox", "stock.start": "Стартові залишки складу",
    "stock.supplier_advance": "Аванс постачальнику", "supplier.consignment": "Змінено реалізацію постачальника", "supplier.delete": "Видалено постачальника", "equipment.save": "Збережено апарат (ТО)", "equipment.service_log": "Записано ТО / ремонт апарата", "equipment.archive": "Апарат прибрано зі списку ТО", "channels.tg_business_check": "Перевірено звʼязок Telegram Business", "supplier.entity_delete": "Видалено ФОП / юрособу постачальника",
    "supplier.entity_save": "Збережено ФОП / юрособу постачальника", "supplier.fx": "Змінено валюту постачальника", "sync.manual": "Ручна синхронізація",
    "task.": "Дія із задачею", "task.generate": "Згенеровано задачі", "techcard.delete": "Видалено техкарту", "techcard.save": "Збережено техкарту",
    "techcards_import_cb": "Техкарти з CleverBox", "telephony.save": "Налаштування телефонії", "telephony.staff": "Номери співробітників у телефонії",
    "telephony.stt_redo": "Повторне розпізнавання дзвінка", "user.password_change": "Змінено пароль", "user.photo": "Змінено фото користувача",
    "visit.material_add": "Додано матеріал до візиту", "visit.material_delete": "Прибрано матеріал з візиту", "visit.material_qty": "Змінено кількість матеріалу візиту",
    "visit.material_reset": "Скинуто матеріали візиту", "visit.materials_close": "Закрито матеріали візиту", "visit.materials_unlock": "Відкрито матеріали візиту",
    "visits.stale_booked_fix": "Виправлено старі незакриті записи", "warehouses.delete": "Видалено склад", "warehouses.save": "Збережено склад",
    "webhook.": "Вебхук", "webhook.create": "Створено вебхук", "work_mode": "Змінено режим роботи CRM",
    "paycal.pay": "Платіж календаря оплачено", "paycal.skip": "Платіж календаря пропущено", "paycal.approve": "Платіж календаря погоджено",
    "paycal.reopen": "Платіж календаря повернуто в план", "paycal.delete": "Платіж календаря видалено", "paycal.edit": "Платіж календаря змінено",
    "paycal.plan_delete": "Видалено регулярний платіж", "paycal.plan_pause": "Регулярний платіж призупинено", "paycal.plan_resume": "Регулярний платіж відновлено",
    "fiscal.open": "Відкрито зміну РРО", "fiscal.close": "Закрито зміну РРО (Z-звіт)", "fiscal.x": "X-звіт РРО", "fiscal.in": "Службове внесення в РРО",
    "fiscal.out": "Службове винесення з РРО", "stock.paycal.pay": "Оплату поставки позначено в календарі", "stock.paycal.skip": "Оплату поставки пропущено",
    "patient.group_add": "Пацієнта додано до групи", "patient.group_remove": "Пацієнта прибрано з групи", "patient.group_del": "Пацієнта прибрано з групи",
    "data.errors_clear": "Очищено журнал збоїв",
}

VERBS = {"create": "створено", "save": "збережено", "update": "оновлено", "edit": "змінено", "delete": "видалено", "add": "додано",
         "archive": "в архів", "restore": "відновлено", "post": "проведено", "cancel": "скасовано", "import": "імпорт", "export": "вивантажено",
         "settings": "налаштування", "sync": "синхронізація", "status": "змінено статус", "send": "надіслано", "pay": "оплата"}

ENTITIES = {"stock_doc": ("документ складу", "/stock/docs/{}"), "patient": ("пацієнт", "/patients/{}"), "plan": ("бюті-план", "/plans/{}"),
            "sale": ("чек", "/sales/{}"), "doctor": ("співробітник", "/specialists/{}"), "appeal": ("звернення", "/appeals/{}"),
            "product": ("товар", "/products/{}"), "amort_asset": ("апарат", "/amort/{}"), "amort_txn": ("рух фонду", None),
            "site_order": ("замовлення магазину", None), "appointment": ("запис", None), "task": ("задача", None), "supplier": ("постачальник", None),
            "finop": ("фіноперація", None), "fin_op": ("фіноперація", None), "pay_item": ("платіж календаря", None), "user": ("користувач", None),
            "techcard": ("техкарта", None), "payreq": ("рахунок на оплату", None), "campaign": ("розсилка", None), "cashbox": ("каса", None)}

KEYS = {"status": "Статус", "kind": "Тип", "number": "Номер", "note": "Примітка", "was": "Було", "on": "Увімкнено", "files": "Файлів",
        "docs": "Документи", "lines": "Рядків", "n": "Кількість", "name": "Назва", "amount": "Сума", "total": "Сума", "comment": "Коментар",
        "user": "Користувач", "login": "Логін", "role": "Роль", "asset": "Апарат", "added": "Додано", "missing": "Не знайдено", "exists": "Уже були",
        "supplier": "Постачальник", "patient": "Пацієнт", "doctor": "Лікар", "day": "Дата", "date": "Дата", "from": "З", "to": "На",
        "price": "Ціна", "qty": "Кількість", "count": "Кількість", "op": "Дія", "item": "Позиція", "cashbox": "Каса", "article": "Стаття",
        "reason": "Причина", "source": "Джерело", "phone": "Телефон", "title": "Назва", "doc": "Документ", "ids": "Номери", "fields": "Поля",
        "old": "Було", "new": "Стало", "value": "Значення", "mode": "Режим", "action": "Дія", "error": "Помилка", "ip": "IP"}

VALUES = {"supply": "поставка", "order": "замовлення", "transfer": "переміщення", "writeoff": "списання", "return": "повернення",
          "inventory": "інвентаризація", "draft": "чернетка", "sent": "надіслано", "posted": "проведено", "cancelled": "скасовано",
          "paid": "оплачено", "planned": "заплановано", "approved": "погоджено", "skipped": "пропущено", "done": "виконано", "new": "новий",
          "in_work": "в роботі", "booked": "записаний", "rejected": "відхилено", "expense": "витрата", "income": "прихід", "pay": "погашення",
          "device": "апарат", "consumable": "розхідник", "True": "так", "False": "ні", "true": "так", "false": "ні"}


def describe(action: str, legacy: dict | None = None) -> str:
    a = action or ""
    if legacy and a in legacy:
        return legacy[a]
    if a in WORDS:
        return WORDS[a]
    parts = a.split(".")
    area = AREAS.get(parts[0], parts[0])
    verb = VERBS.get(parts[-1], parts[-1].replace("_", " ")) if len(parts) > 1 else ""
    return f"{area}: {verb}" if verb else area


def _val(k: str, v) -> str:
    if isinstance(v, bool):
        return "так" if v else "ні"
    if isinstance(v, (int, float)) and k in ("amount", "total", "price", "sum"):
        return f"{v:,.2f} ₴".replace(",", " ")
    if isinstance(v, list):
        return ", ".join(_val(k, x) for x in v[:12]) + (f" … (+{len(v) - 12})" if len(v) > 12 else "")
    if isinstance(v, dict):
        return "; ".join(f"{KEYS.get(kk, kk)}: {_val(kk, vv)}" for kk, vv in list(v.items())[:6])
    s = str(v)
    return VALUES.get(s, s)


def details(det) -> list[tuple[str, str]]:
    """Деталі → [(підпис, значення)] українською, без \\u-екранування."""
    if not det:
        return []
    if isinstance(det, str):
        try:
            det = json.loads(det)
        except ValueError:
            return [("", det)]
    if not isinstance(det, dict):
        return [("", _val("", det))]
    return [(KEYS.get(k, k), _val(k, v)) for k, v in det.items() if v not in (None, "", [], {})]


def entity(e) -> tuple[str, str | None]:
    if not e.entity:
        return "", None
    label, url = ENTITIES.get(e.entity, (e.entity.replace("_", " "), None))
    txt = f"{label} #{e.entity_id}" if e.entity_id else label
    return txt, (url.format(e.entity_id) if url and e.entity_id else None)


def area(action: str) -> str:
    """Блок журналу для дії: «sale.create» → «Продажі»."""
    return AREAS.get((action or "").split(".")[0], "Інше")
