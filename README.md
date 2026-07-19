# LoopTrack

LoopTrack 是一個行動優先的環狀路線規劃器。使用者可以搜尋地點或點擊地圖加入路線點，依健走、跑步、單車模式貼合道路，接著用瀏覽器 GPS 導航、偏航重算，最後分享連結或匯出 GPX。

## 主要功能

- 地點搜尋與地圖點選規劃
- 自動閉合 `A → … → A` 路線
- 健走、跑步、單車專用路由與合理的時間／配速估算
- 非阻塞路線請求、重複查詢快取與公開 API 速率限制
- GPS 即時位置、準確度、平滑速度、到點進度與偏航重算
- 路線點插入、排序、單點刪除、復原與全路線檢視
- GPX 匯入／匯出、可分享連結、JSON 進階備份
- 本機自動儲存規劃內容；不持久保存 GPS 位置
- 手機、平板與桌機響應式介面

## 技術架構

- Python 3.14、[NiceGUI](https://nicegui.io/) 與 Leaflet
- FOSSGIS OSRM foot／bike 路由服務
- OpenStreetMap Nominatim 地點搜尋
- OpenStreetMap 圖磚
- `uv` 管理環境與相依套件

路線與搜尋都在 NiceGUI 的 I/O worker 執行，不會阻塞互動事件。GPS 更新只移動定位與精確度圖層；規劃路線改變時才重畫路線圖層。

## 執行

```bash
uv run app.py
```

開啟 [http://localhost:8081](http://localhost:8081)。LoopTrack 預設使用 8081 port；如需改用其他 port，可透過 `PORT` 環境變數設定。

### 手機 HTTPS 測試

LoopTrack 不會自行啟動或管理 tunnel。若要在手機上測試 GPS，請另開一個 terminal 使用 Cloudflare Tunnel：

```bash
cloudflared tunnel --url http://localhost:8081
```

如需設定 NiceGUI 的本機儲存簽章密鑰，請在啟動應用程式的 terminal 設定 `LOOPTRACK_STORAGE_SECRET`；不要將實際密鑰提交到 Git：

```bash
LOOPTRACK_STORAGE_SECRET='replace-in-production' uv run app.py
```

瀏覽器 GPS 在手機上需要 HTTPS 或 localhost。

## 測試

```bash
uv run python -m unittest discover -s tests -v
```

測試涵蓋地理距離、折線偏航距離、GPX、分享連結、路由回應驗證與快取。

## 外部服務與隱私

- 搜尋文字會送到 Nominatim。
- 計算路線時，規劃座標會送到 FOSSGIS routing server。
- 分享連結會把精簡後的路線點編碼在網址中；只有使用者按下分享時才會產生。
- GPS 位置只用於目前的瀏覽器工作階段，不寫入 LoopTrack 本機儲存。

公開服務都有使用政策與容量限制。LoopTrack 會快取相同請求並將搜尋／路由節流至每秒最多一次；正式大流量部署應改接自管或有 SLA 的服務。

## 檔案

- `app.py`：介面、狀態、GPS、路線工作流、分享與 GPX 操作
- `routing.py`：OSRM profile 路由、回應驗證、快取與節流
- `geocoding.py`：Nominatim 搜尋、快取與節流
- `utils.py`：地理計算、GPX、分享 token 與 JSON 工具
- `tests/`：標準函式庫 `unittest` 測試
