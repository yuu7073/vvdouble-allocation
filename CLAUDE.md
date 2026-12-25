# 採購開發中心

單檔網頁工具，改 `index.html`，推上 main 就會更新正式網站。

## 每次修改都要做

1. 改完先跑自動檢查，全部通過才可以推上 GitHub：

   ```
   pip install playwright
   npm i --prefix /tmp/vvdeps html2canvas@1.4.1
   VV_NODE_MODULES=/tmp/vvdeps/node_modules python3 tests/check.py
   ```

2. 有不通過就先修好再重跑，不要請使用者幫忙試。不可以為了通過而刪掉或放寬檢查。
3. 新增功能或修好一個錯誤時，在 `tests/check.py` 補上對應的檢查。
4. 回覆時說明通過幾項、哪些沒驗到。

## 檢查測不到，要另外確認

- 資料庫規則：不登入從外面讀資料要被拒絕，自行註冊要是關閉的。
- 更新到 Google 排程表：需要真的 Google 登入。
- 推上去之後，正式網站是不是已經換成新版。

## 限制

- 檢查只用示範資料，不可以改成連正式資料庫。
- 這個 repo 是公開的，檔案裡不放人名、廠商、成本、密碼或金鑰。
