# pico-ir-controller
制作中

## 今の状態
ver.11/23
![今回ブレッドボード上で組んだ赤外線照明スイッチの試作回路](/docs/2026-11-23.jpg)

詳しい経緯と結果は、[今回の試作記録](docs/2026-11-23-first-prototype.md)にまとめた。

## 使ったもの

- Raspberry Pi Pico 2 WH / MicroPython
- VS Code / MicroPico
- VS1838B（赤外線受信）
- 940nmの赤外線LED、C1815、抵抗、ブレッドボード
- [peterhinch/micropython_ir](https://github.com/peterhinch/micropython_ir)（ライブラリを使う送信テスト）

受信はGP16、送信はGP15を使っている。これは使用した照明向けの実験なので、別の照明で使う場合はリモコンの信号を読み取って確認する。

## ファイル

| ファイル | やっていること |
| --- | --- |
| [receiver_test.py](pico/receiver_test.py) | リモコンを受信して、アドレス・コマンド・反転値を取り出す |
| [transmitter_test.py](pico/transmitter_test.py) | GP15を0.5秒ずつON/OFFする回路確認。リモコン信号は送らない |
| [carrier_test.py](pico/carrier_test.py) | 38kHzの赤外線を出して、VS1838Bで0.1秒間検出する |
| [nec_sender_test.py](pico/nec_sender_test.py) | 手書きのPWM処理で、消灯信号を1秒ごとに送る |
| [pio_sender_test.py](pico/pio_sender_test.py) | ライブラリを使って、点灯信号を1回送る |
| [loopback_test.py](pico/loopback_test.py) | ライブラリで送った点灯信号を受け直して解析する |

`pio_sender_test.py`と`loopback_test.py`には、Pico側に`ir_tx`のインストールが必要。

PC側に`mpremote`をインストールし、MicroPicoを切断してから、PCのターミナルで実行した。

```powershell
py -m mpremote connect auto mip install "github:peterhinch/micropython_ir/ir_tx"
```

実行するときはMicroPicoへ再接続し、対象ファイルを開いて`MicroPico: Run Current File on Board`を使う。

## Windowsの登録アプリ

VS1838Bの出力をGP16、5639の白線をGP15に接続する。PicoにMicroPythonと上記の `ir_tx` をセットアップしておく。

初回はPCで `py -m pip install -r pc-app/requirements.txt` を実行する。VS CodeでMicroPicoを切断してから、`pc-app/起動.pyw` を開く。コマンドで起動する場合は `py pc-app/main.py` を使う。

1. 「＋ 新規登録」を押して、8秒以内にVS1838Bへ向けてリモコンのボタンを短く押す。
2. 名前を付けて保存する。信号はWindowsの `%LOCALAPPDATA%\PicoIRController\signals.json` に保存される。
3. 一覧から信号を選んで「送信」を押すか、信号をダブルクリックする。通知領域のアイコンを右クリックして信号名を選んでも送信できる。

一覧で選んだ信号は「名前を変更」・「削除」で整理できる。通知領域のメニューも保存内容に連動する。ウィンドウの×は通知領域に格納し、完全に閉じるときは「終了」を選ぶ。

受信したパルスの長さを保存し、通常は38 kHzで再送する。Daikin2形式と確認できたエアコン信号は、先頭を含めて波形を組み立て直し、36.7 kHzで送信する。約40 ms以上の無信号を区切りとして1つの信号を取り込むため、それ以上の間隔で分割される機器は個別の確認が必要。

配線を変えるときはUSBを抜く。LEDには電流制限抵抗と駆動回路を使い、家庭用100V配線や照明内部には触れない。
