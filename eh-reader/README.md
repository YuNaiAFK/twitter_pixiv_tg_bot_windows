# EH 畫廊閱讀室

只需部署一份，Windows 和 Termux 可共用。Worker 只儲存標題與圖片網址，**任何拿到頁面連結的人都能閱讀**。不提供索引、線上編輯器或瀏覽統計。請只發布有權公開的內容。

## 部署

在已安裝 Wrangler 的電腦進入本目錄。登入後先確認選對 Cloudflare 帳號：

```sh
wrangler login
wrangler d1 create eh-reader
```

複製 `wrangler.toml` 為 `wrangler.local.toml`，把副本中的 `REPLACE_WITH_D1_ID` 換成剛建立的資料庫 ID。然後執行：

```sh
wrangler d1 execute eh-reader --config wrangler.local.toml --remote --file schema.sql
wrangler deploy --config wrangler.local.toml
wrangler secret put WRITE_TOKEN --config wrangler.local.toml
```

在密碼管理器產生至少 32 碼的隨機密鑰，於最後一個指令提示時貼上。尚未設定密鑰時所有寫入都會被拒絕。請勿提交密鑰或貼到聊天。

## 啟用

在 Bot 的 .env 填入部署結果與相同密鑰，重啟 Bot。使用獨立的 HTTPS 網域，不要加入路徑。

```ini
EH_READER_URL=https://eh-reader.你的子網域.workers.dev
EH_READER_TOKEN=填入與_WRITE_TOKEN_相同的密鑰
```

選「自建閱讀頁 · 顯示圖」後，點回覆中的作品名稱。再次解析相同作品時會驗證頁面與圖片，必要時原址更新。切換前已分享的 Telegraph 網址不會被刪除或改寫；舊快取不直接當作自建頁。清空兩項並重啟即可切回 Telegraph。頻道及其他 Bot 已有的轉貼結果維持原連結，本機壓縮包製作不受影響。

## Telegram Mini App（建議）

1. 部署新版 Worker，確認 `https://你的閱讀網域/app` 顯示「從聊天開啟畫廊」。
2. 在 [BotFather](https://t.me/BotFather) 為 Bot 啟用 Main Mini App，網址填上面的 `/app`，不用加參數。
3. 在 Bot 的 `.env` 設定 `EH_READER_MINI_APP=你的Bot使用者名稱`，重啟 Bot。

點選新訊息中的作品名稱會透過 `startapp` 開啟指定畫廊；首次開啟可能需要確認。頁面只使用公開的畫廊 ID，不需要登入。旁邊的「原始網頁」保留瀏覽器入口。直接從 Bot 個人頁啟動時會顯示使用說明，不列出畫廊。

Mini App 優先於 Instant View。清空 Mini App 設定即可退回下方方案；兩者皆未設定時只提供原始網址。既有訊息不改寫。

## Telegram 即時預覽

在 [My Templates](https://instantview.telegram.org/my/) 輸入已發布的閱讀頁網址，將 [範本](instant-view.txt) 貼到 Rules，儲存並確認標題及圖片完整。從「View in Telegram」分享連結複製 rhash 參數值，填入 Bot 的 `.env`：`EH_READER_IV_RHASH=範本值`，重啟 Bot。

新回覆的作品名稱會連到 Instant View，旁邊的「原始網頁」可直接開啟網站。範本與網域綁定，換網域時請重新設定。留空則只使用原網址。快取保留原網址，舊訊息不會自動改寫。

## API 範圍

僅相容 Bot 使用的 Telegraph 表單子集：POST /createPage、POST /editPage/{path} 接受 access_token、title、content；成功回傳 ok 與 result.path、result.url、result.title。content 是 UTF-8 JSON，最多 128 KiB，支援 h3、p、em、strong 與 HTTPS img。超限會拒絕整份，不會只刊登部分圖片。GET /{path} 讀取 HTML。密鑰只存放在 Worker Secret 與 Bot 設定，不寫入頁面快取。

本機測試：安裝 Miniflare 4 後在本目錄執行 `node test.cjs`，使用暫存 D1，不寫入線上資料庫。
