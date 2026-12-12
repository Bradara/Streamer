# Streamer за Stremio

Добавката е малък уеб сървър на Python без външни библиотеки. Ползва кода на Kodi разширението от `plugin.video.streamer/resources/lib` (доставчици, субтитри, TMDB) и го представя по [протокола за добавки на Stremio](https://github.com/Stremio/stremio-addon-sdk/blob/master/docs/protocol.md).

## Хостинг във Vercel (еднократно)

1. В [vercel.com](https://vercel.com) → *Add New… → Project* → изберете GitHub хранилището **Streamer** → *Import*.
2. *Framework Preset*: **Other**. Останалото не се пипа: *Root Directory* е коренът на хранилището, а `vercel.json` казва всичко останало.
3. *Deploy*. След около минута добавката е на адрес като `https://streamer-xxxx.vercel.app`.
4. Отворете `https://streamer-xxxx.vercel.app/configure`.

Безплатният план (Hobby) стига. Сървърът е във Франкфурт (`fra1`), по-близо до българските сайтове за субтитри.

## Инсталиране в Stremio

1. На телевизора: **Stremio** от Google Play. Влезте с Stremio акаунт.
2. На телефона или компютъра отворете `…/configure`. Изберете доставчиците и въведете ключовете (по желание):
   - **TMDB**: български заглавия, резюмета и постери;
   - **OpenSubtitles** и **SubSource**: още източници на субтитри.
3. *Инсталирай в Stremio* (ако на устройството има Stremio) или *Отвори в Stremio Web*. Влезте със същия акаунт.
4. Добавката се синхронизира и на телевизора.

Линкът съдържа ключовете и паролата. Не го споделяйте.

## Обновяване

Всеки `git push` в `main` → Vercel качва новата версия за около минута. Нищо не се прави на телевизора. Само ако се добави нов ред на началния екран (нов каталог), Stremio може да не го покаже, докато добавката не се инсталира отново от същия линк.

## Какво прави

| Заявка от Stremio | Отговор |
| --- | --- |
| каталози (редове на началния екран, търсене) | YTS, The Pirate Bay (филми и сериали, по едно заглавие на IMDb номер), rutor.info (филми и сериали), Internet Archive |
| потоци за `tt…` (всеки филм или епизод в Stremio) | филми: YTS, TPB, rutor; епизоди: EZTV, TPB, rutor. От сезонен пакет се взима файлът на епизода (`fileIdx`) |
| страница на заглавие от rutor / Archive / TPB без IMDb | нашата, с файловете от торента като епизоди при сериалите |
| субтитри | subs.sab.bz, subsunacs.net, subsbg.com, OpenSubtitles, SubSource. Stremio подава името на файла и хеша му, а подбирането е същото като в Kodi |

Субтитрите от безплатните сайтове се свалят още при търсенето. Предлагат се само тези, които наистина имат файл за това видео. RAR архивите се отварят с `bin/7zzs` (официалната статична Linux версия на 7-Zip от 7-zip.org, лиценз в `bin/7zzs-License.txt`).

Отговорите се кешират в CDN-а на Vercel: каталози 1 час, потоци 30 минути, субтитри 6 часа.

## Локален тест

```bash
python -m stremio.local          # http://127.0.0.1:7000/configure
```

Stremio на същия компютър приема `http://127.0.0.1:7000/manifest.json`. За всеки друг адрес иска HTTPS. На Windows RAR архивите се отварят с инсталирания 7-Zip.

## Файлове

```text
api/index.py         входна точка за Vercel (всички адреси се пренасочват тук от vercel.json)
stremio/addon.py     WSGI приложението: адреси, manifest, кеширане
stremio/catalogs.py  каталози, страници на заглавия, TMDB и Cinemeta
stremio/streams.py   торенти за IMDb номер и за нашите заглавия
stremio/subs.py      субтитри: търсене и сваляне по поискване
stremio/rar.py       RAR архиви през 7-Zip
stremio/configure.html  страницата с настройките
stremio/local.py     локален сървър за тестове
```
