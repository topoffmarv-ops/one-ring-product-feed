# Компактный товарный фид One Ring

## Откуда берутся цены

Генератор начинается с 11 утверждённых ID карточек. Он читает [публичную выгрузку Tilda](https://one-ring.life/tstore/yml/b12738105ae84fc9cfc0874e58e816df.yml), получает свежие публичные цены карточек и сверяет базовую цену с YML Tilda. Фото проверяются по HTTPS. Фид включает по одному предложению на карточку, с исходным ID карточки Tilda. Кольцемер в список не входит. UTM и YCLID добавляются средствами Директа, URL в этом файле чистые.

Действующая акция считывается из опубликованных условий на карточках и в [каталоге](https://one-ring.life/catalog). Сейчас на сайте указано окончание 15.12.2026 в 00:00 МСК. В генераторе нет фиксированной даты окончания или назначенной заранее цены. После наступления опубликованной границы следующая сборка снова читает карточки и сверяет базовую цену с Tilda. При новой акции того же формата её условия считываются автоматически. Если Tilda изменит формат отображения известной акции, разметку цен или URL, потребуется адаптация. Проверка читает опубликованный HTML и известную конфигурацию Tilda. Сумму фактического платежа она не проверяет.

## Локальная проверка

Из корня проекта:

```powershell
python -X utf8 -m unittest discover -s tests
node --test deploy/compact-feed/worker.test.mjs
python -X utf8 -m one_ring_ads.compact_feed
python -X utf8 -m one_ring_ads.compact_feed --publication --output data/compact-feed-verification.json
```

Первая сборка пишет только локальный `data/one-ring-compact.yml`, вторая готовит JSON с этим XML, SHA-256, временем проверки и, если действует акция, границей допустимости акционной цены. При несовпадении цены, неполном наборе, недоступной карточке, повреждённом источнике или неизвестных условиях известной акции процесс завершается с ошибкой и не заменяет предыдущую версию.

## Публикация после отдельного разрешения

Подготовлены GitHub Actions и Cloudflare Worker с KV. Такой вариант повторно использует Python, даёт постоянный HTTPS и контроль свежести. Один статический хостинг не обеспечит выдачу 503 по возрасту файла. Полная проверка 11 HTML-страниц и изображений единственным бесплатным Worker не выбрана из-за лимитов вычислений и необходимости отдельно настроить оповещения. [Лимиты Cloudflare Workers](https://developers.cloudflare.com/workers/platform/pricing/)

1. Создайте отдельный репозиторий только для фида. Для бесплатных стандартных GitHub runners это может быть публичный репозиторий с файлами `one_ring_ads/__init__.py`, `one_ring_ads/compact_feed.py`, `tests/test_compact_feed.py`, `.github/workflows/compact-feed.yml` и `deploy/compact-feed/`. Не переносите весь проект, базы, журнал, реальные отчёты или `.env`. В приватном репозитории проверьте квоту минут или уже имеющийся постоянно работающий runner. [Тарификация GitHub Actions](https://docs.github.com/en/billing/concepts/product-billing/github-actions)
2. После разрешения создайте namespace KV на бесплатном тарифе Cloudflare. В `deploy/compact-feed/` скопируйте `wrangler.toml.example` в `wrangler.toml`, впишите ID namespace, разверните Worker через Wrangler. Публичный путь — `https://<имя-воркера>.<поддомен>.workers.dev/one-ring.yml`. Worker принимает только GET и HEAD. Секрета для чтения нет. [Лимиты KV](https://developers.cloudflare.com/kv/platform/limits/)
3. В настройках GitHub Actions задайте variables `CF_ACCOUNT_ID` и `CF_FEED_NAMESPACE`, а `CF_KV_TOKEN` храните как secret. Выдайте ему минимум необходимых разрешений Workers KV Storage Write и ограничьте аккаунтом. Не используйте глобальный API-ключ. Настройте письмо GitHub только на неудачные запуски с учётной записи, которая включает расписание. [Метод записи KV](https://developers.cloudflare.com/api/resources/kv/subresources/namespaces/subresources/values/methods/update/) · [Уведомления GitHub](https://docs.github.com/en/subscriptions-and-notifications/how-tos/managing-github-actions-notifications)
4. Установите `COMPACT_FEED_ENABLED=true`. Сначала оставьте `COMPACT_FEED_PUBLISH` выключенным и выполните ручной пробный запуск. Проверьте 11 предложений и цены на карточках. Для первой публичной проверки после разрешения включите `COMPACT_FEED_PUBLISH=true`, выполните запуск, откройте постоянный URL и проверьте содержимое. Используйте отдельное тестовое хранилище для испытания ошибки и просрочки. Затем дождитесь как минимум двух запусков по расписанию и проверьте, что время в YML меняется, а ошибка сборки вызывает письмо. Изменение цены проверено локальным тестом на синтетических данных; следующую естественную смену цены можно сверить с сайтом, не меняя его для теста.
5. Задание запланировано на 07, 22, 37 и 52 минуты каждого часа. GitHub может задерживать или пропускать запуск. Успешная сборка заменяет одно значение KV, неудачная оставляет предыдущее. Worker возвращает 503 при отсутствии версии, повреждении XML относительно контрольной суммы, просрочке 40 минут или наступлении границы акции из выданной версии, если файл ещё не обновился. При пропущенном запуске письма о неудаче может не быть; отдельный внешний мониторинг не настроен. [Ограничения расписания](https://docs.github.com/en/actions/how-tos/troubleshoot-workflows)
6. Директ подключайте отдельной операцией после проверки HTTPS и расписания. Яндекс обычно получает фид раз в сутки, иногда чаще. Свежий файл по URL или ответ 503 не гарантируют немедленного изменения ранее импортированной цены. [Обновление фидов в Директе](https://yandex.ru/support/direct/ru/feeds/add)

Общая реклама «Умное кольцо нового поколения» может использовать существующее комбинаторное объявление с главной или каталогом. Фиктивный товар для этого не нужен.

## Подключение уже созданного Worker и KV

Существующий Worker читает `FEED/current`. Для публикации в GitHub откройте Settings → Secrets and variables → Actions.

- Secret `CF_KV_TOKEN` — в Cloudflare «My Profile → API Tokens → Create Token → Custom Token». Выберите разрешение аккаунта Workers KV Storage Edit (в документации API — Workers KV Storage Write) и ограничьте нужным аккаунтом.
- Variable `CF_ACCOUNT_ID` — Account ID нужного аккаунта, из раздела Overview Cloudflare.
- Variable `CF_FEED_NAMESPACE` — ID существующего namespace `one-ring-product-feed` в разделе Storage & databases → KV. Указывайте ID, а не имя namespace или имя binding.
- Variable `COMPACT_FEED_ENABLED=true` включает подготовку и проверку. Сначала оставьте `COMPACT_FEED_PUBLISH` выключенной и запустите workflow вручную.
- После успешной проверки установите `COMPACT_FEED_PUBLISH=true` и повторите Run workflow. Успешный запуск должен подтвердить, что публичный адрес возвращает байт в байт тот же новый XML из 11 предложений. Возможна небольшая задержка распространения KV.

Репозиторий не требует секретов Яндекса или доступа на запись в Tilda. Проверка выполняется каждые 15 минут. Если сборка или локальная проверка Worker не прошла, ключ `current` не перезаписывается. Устаревший ключ Worker перестаёт отдавать по своим правилам свежести.

[Запись Cloudflare KV](https://developers.cloudflare.com/api/resources/kv/subresources/namespaces/subresources/values/methods/update/) · [Секреты GitHub Actions](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets)
