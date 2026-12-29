# Cisa

[English guide](README.en.md)

Cisa は Cerune で作った小さな仮想 CPU です。命令を組み立てて ROM ファイルを作り、レジスタやスタックが 1 命令ずつどう変わるかを確認できます。

自作言語で CPU を動かしてみたい。そこから始まりました。将来 FPGA に進むとしたら何が必要になるか、まずはソフトウェアで CPU・メモリ・入出力を作りながら調べています。

## まず動かす

[Cerune v0.12.0](https://github.com/Cerune-Lang/Cerune/releases/tag/v0.12.0) を用意し、Cisa のディレクトリで実行します。

```sh
cerune project run cpu --manifest Cerune.toml --allow-read .
```

スタックから値を取り出し、入れ子の呼出しから戻る例です。`20`、`10`、`12` の順に表示されます。呼出し位置やレジスタも見るには、同じコマンドの末尾に `-- --trace` を付けます。

### ボタンの変化を ROM に書き出して実行する

新しいフォルダを一つ用意します。`--allow-read .` でプロジェクトのソースを、`--file-root roms` で実行中に扱うファイルの場所を指定します。

```sh
mkdir roms
cerune project run buttons --manifest Cerune.toml --allow-read . --file-root roms
cerune project run rom --manifest Cerune.toml --allow-read . --file-root roms -- buttons.rom
cerune project run rom --manifest Cerune.toml --allow-read . --route vm --file-root roms -- buttons.rom --trace
```

[buttons](src/buttons.ceru) は `buttons.rom` を新規作成します。作り直す場合は空のフォルダを指定してください。[rom](src/rom.ceru) は同じファイルを何度でも実行できます。最初の表示は新たに押したボタンの `4`、次はどちらかの時点で押していたボタンの `7` です。

`--trace` を付けると、各命令を実行した直後に 1 行ずつ記録が加わります。例えば 1 行目の `pc: 0` は実行した命令の番号、`word` はその命令を整数で読んだ値です。`after` の `regs` の先頭は 3、次に読む `pc` は 1 になります。`OUT` では値の次にその命令の記録が出ます。`state` は実行中に `Running{}`、停止命令で `Halt{}` になり、失敗した命令では `BadCall{}` などの理由が入ります。記録にはレジスタの値も入るので、共有前に内容を確認してください。

| 使い方 | 入力と出力 |
| --- | --- |
| [cpu](src/cpu.ceru) | 内蔵した 17 命令を実行。入力ファイルは不要 |
| [buttons](src/buttons.ceru) | [命令の組立て](src/isa.ceru)から 8 命令、32 バイトのファイルを作成 |
| [rom](src/rom.ceru) | `--` の後にファイル名を 1 個指定。末尾に `--trace` を追加可能 |

### ROM の読み方

[CPU](src/machine.ceru) は先頭から 4 バイトを 1 命令として、下位バイトから順に読みます。先頭の 4 バイトが 0 番の命令です。例えば `03 00 00 01` は `0x01000003`、つまり `MOVI r0, 3` です。命令番号を 4 倍すると、その命令の先頭バイトの位置になります。

- 16 ビットの分岐先で指定できる全範囲に合わせ、1～65,536 命令を受け付けます。空のファイルや末尾に端数があるファイルは最初の命令を実行する前に止まります。
- ファイルを一度読み込み、実際に通った命令をその都度 4 バイトずつ取り出します。`CALL` と `RET` は飛び先を確認してからスタックを更新します。`JMP` と成立した `JZ` は次の読取り時に飛び先を確認します。
- `HALT` はその場で終了します。100 命令目でも実行中なら `cycle limit reached` が出ます。命令の誤りや実行上限は仮想 CPU の結果として標準出力に現れます。ファイルの未接続や読取り失敗、262,144 バイトの超過は Cerune の `file-v1` 診断で停止します。

## CPU とメモリ

```text
Cisa
├─ Machine
│  ├─ CPU
│  │  ├─ 8 x u32 General Purpose Registers
│  │  ├─ Program Counter
│  │  ├─ Stack Pointer
│  │  ├─ Zero Flag
│  │  ├─ Carry Flag
│  │  └─ Instruction Decoder
│  │
│  └─ RAM
│     ├─ 16 x u32 words
│     └─ Stack
│
└─ ROM
   └─ u32 fixed-width instructions
```

Program Counter は ROM 上の命令番号を持ちます。RAM のアドレスは `u32` 1 語ごとに増えます。

```text
RAM[0]
RAM[1]
...
RAM[14]
RAM[15]
```

Stackは同じRAMを使い、上端から下方向へ伸びます。

```text
empty:

sp = 16

PUSH:

sp = sp - 1
RAM[sp] = value

POP:

value = RAM[sp]
sp = sp + 1
```


## 現在のISA

命令はすべて32bit固定長です。

| 命令 | 内容 |
| --- | --- |
| `MOVI rd, imm` | 16bit即値をregisterへ入れる |
| `ADD rd, rs1, rs2` | 32bit加算 |
| `SUB rd, rs1, rs2` | 32bit減算 |
| `AND rd, rs1, rs2` | 両方が 1 のビットを残す |
| `OR rd, rs1, rs2` | どちらか一方でも 1 のビットを残す |
| `XOR rd, rs1, rs2` | 2 つの値で異なるビットを残す |
| `JMP target` | 無条件branch |
| `JZ target` | Zero flagによる条件branch |
| `LOAD rd, address` | RAMからregisterへ読む |
| `STORE rs, address` | registerからRAMへ書く |
| `PUSH reg` | registerの値をstackへ積む |
| `POP reg` | stackからregisterへ取り出す |
| `CALL target` | 次のPCをRAM stackに積んでtargetへ分岐する |
| `RET` | RAM stackから戻り先PCを復元する |
| `OUT reg` | registerの値を表示する |
| `HALT` | CPUを停止する |

### 32 ビットを超えるとき

Cisa の `ADD` は Cerune の `wrapping_add` で和の下位 32 ビットをレジスタに入れます。結果が左の入力より小さいときは桁上がりです。`SUB` では `wrapping_sub` を使い、左の入力が右より小さいときに桁借りを記録します。

| 計算 | レジスタに残る値 | Zero | Carry |
| --- | ---: | ---: | ---: |
| `0xffffffff + 1` | 0 | 1 | 1 |
| `0 - 1` | 4294967295 | 0 | 1 |
| `1 + 1` | 2 | 0 | 0 |
| `1 - 1` | 0 | 1 | 0 |

Cerune の通常の `+` と `-` は型の範囲を超えるとその場で停止します。CPU の命令では下位 32 ビットを次の計算に使うため、[値を型の範囲に戻す演算](https://github.com/Cerune-Lang/Cerune/blob/v0.12.0/examples/wrapping.ceru)を選びました。

### ボタンの変化を取り出す

3 個のボタンの状態を下位 3 ビットに記録し、押されているときに 1 とします。前回が `011`、今回が `110` のとき、新たに押されたのはどのボタンでしょうか。

```text
MOVI r0, 3       // 前回 011
MOVI r1, 6       // 今回 110
XOR  r2, r0, r1  // 状態が変わった 101
AND  r2, r2, r1  // そのうち今押されている 100
OUT  r2          // 4
OR   r3, r0, r1  // どちらかの時点で押されていた 111
OUT  r3          // 7
HALT
```

新たに押されたのは左端のボタンです。この例は [ボタンの例](src/buttons.ceru)で組み立てる命令を読みやすく表記したものです。`AND r2, r2, r1` のように同じレジスタを指定したときは、書込み前の値で計算します。3 命令とも、32 ビットの結果が 0 のときだけ Zero を立てます。Carry は常に 0 になります。状態が変わったときだけ処理するには、`XOR` の直後の `JZ` で変化がない場合を飛ばせます。

## 命令形式

RRR形式:

```text
31        24 23        16 15         8 7          0
+-----------+------------+-------------+------------+
|  opcode   |     rd     |     rs1     |    rs2     |
+-----------+------------+-------------+------------+
```

`ADD`、`SUB` と、`AND`（命令番号 13）、`OR`（14）、`XOR`（15）で使います。レジスタは 8 個あるので、現在の CPU は各番号の下位 3 ビットを使います。たとえば 8 は `r0`、255 は `r7` を指します。

RI16形式:

```text
31        24 23        16 15                       0
+-----------+------------+--------------------------+
|  opcode   |   rd/rs    |      immediate:16        |
+-----------+------------+--------------------------+
```

MOVI / LOAD / STOREなどで使います。

J16形式:

```text
31        24 23        16 15                       0
+-----------+------------+--------------------------+
|  opcode   |   unused   |        target:16         |
+-----------+------------+--------------------------+
```

JMP / JZで使います。

R形式:

```text
31        24 23        16 15                       0
+-----------+------------+--------------------------+
|  opcode   |    reg     |          unused          |
+-----------+------------+--------------------------+
```

OUT / PUSH / POPなどで使います。


## Stack

内蔵 ROM では、stackのLIFO動作を確認しています。

人間向けに書くとこんなプログラムです。

```asm
MOVI r0, 10
PUSH r0

MOVI r0, 20
PUSH r0

POP r1
OUT r1

POP r2
OUT r2

HALT
```

実行結果:

```text
20
10
```

最後にPUSHした20が最初にPOPされ、その次に10が取り出されます。

さらにネストしたCALL / RETも試します。

```asm
CALL subroutine       ; return addressをRAM stackへ積む
OUT r3                ; サブルーチン実行後の値（12）
HALT

subroutine:
MOVI r3, 4
CALL inner
RET

inner:
MOVI r4, 8
ADD r3, r3, r4
RET
```

CALLは次の命令番号をstackへ保存して分岐し、RETは保存されたPCへ戻ります。ROM外へのCALL、空stackでのRET、ROM外の戻り先、満杯stackでのCALLを検出して停止します。これはCisaのゲスト命令であり、Cerune本体の再帰には依存しません。

内蔵 ROM はLIFO検証とネストしたCALL / RETの両方を実行します。期待する出力は次の通りです。

```text
20
10
12
```

[登録テスト](Cerune.test.toml) で上の3行と正常終了を照合します。Cisa のスタックは16 wordで、CALLの戻り先とPUSHしたデータは同じRAMを使います。呼出規約や任意のプログラムのstack安全性を提供するものではありません。

## CeruneのDogfooding

CisaはCeruneそのもののDogfoodingでもあります。

[Cerune.toml](Cerune.toml) の `cpu` を指定して起動します。Cerune v0.12.0 で次のコマンドを試せます。最後のコマンドで同じ ROM を HIR・MIR・SSA・VM の4経路で検証します。

```sh
cerune project check --manifest Cerune.toml --allow-read . --sources
cerune project run cpu --manifest Cerune.toml --allow-read . --route vm
cerune project test --manifest Cerune.toml --tests Cerune.test.toml --allow-read .
```

同じ命令列を使って、CPU の計算と配布した実行ファイルの両方を確かめます。

```text
ROM → CPU・RAM・スタック
       ├─ HIR / MIR / SSA / VM  → 20, 10, 12
       └─ Native → 梱包 → 展開  → 20, 10, 12
```

### CPU をビルドし、展開先で同じ ROM を動かす

Linux x64 で Clang を使う例です。コマンド名が `clang-22` なら、先に `export CLANG=clang-22` を実行します。[配布の設定](Cerune.release.toml)で、実行ファイルにも [`nested-calls`](Cerune.test.toml) を指定します。入れ子の呼び出しから戻ると、`20`、`10`、`12` が1行ずつ出ます。

```sh
out=$(mktemp -d)
linker=$(command -v "${CLANG:-clang}")
cerune project build native cpu --manifest Cerune.toml --allow-read . --target x86_64-unknown-linux-gnu --linker "$linker" -o "$out/built"
cerune project release verify --manifest Cerune.toml --tests Cerune.test.toml --release Cerune.release.toml --target x86_64-unknown-linux-gnu --allow-read . --build "$out/built" --receipt "$out/candidate.json"
cerune project release package --receipt "$out/candidate.json" --build "$out/built" --archive "$out/cpu.tar.gz"
```

`verify` は4経路と実行ファイルの結果を `candidate.json` に記録します。`package` は展開したファイルの SHA-256 と実行結果を照合し、成功すると `$out/cpu.tar.gz` を保存します。


## やりたいこと

最終的には、Cerune上で小さなコンピュータを一通り作ってみたいです。

```text
Cisa
├─ CPU
│  ├─ Registers
│  ├─ Program Counter
│  ├─ Stack Pointer
│  ├─ ALU
│  ├─ Flags
│  └─ Instruction Decoder
│
├─ ISA
│  ├─ Arithmetic
│  ├─ Bit operations
│  ├─ Branch
│  ├─ Load / Store
│  ├─ Push / Pop
│  ├─ Call / Return（基本命令は実装済み）
│  └─ I/O
│
├─ Memory
│  ├─ ROM
│  ├─ RAM
│  └─ Stack
│
├─ Devices
│  ├─ Timer
│  ├─ Controller Input
│  ├─ Framebuffer
│  └─ Sound?
│
├─ Tooling
│  ├─ Assembler
│  ├─ Debug / Trace
│  └─ ROM image（作成・読取りに対応）
│
└─ Software
   ├─ Boot ROM
   ├─ Runtime / small OS?
   └─ Games / Programs
```

まずは32bit程度の小さな仮想CPUとして作っていく予定です。

CPUだけで終わらず、RAM、スタック、割り込み、タイマー、画面、入力なども実装して、最終的には小さな仮想ゲーム機くらいまで持っていけたら面白そうです。

その過程でCerune側に必要になった機能は、実際の用途を見ながら追加していきます。

そして、もし本当にCeruneからハードウェアを生成できそうなら、

```text
Cisa
  ↓
Cerune
  ↓
FPGA向けの何か
  ↓
Verilog?
  ↓
FPGA
```

みたいなところまで行ってみたいです。

今のところ、そこまで本当に行けるのかは分かりません。  
その確認も含めてCisaを作ります。


## 名前の由来

Cerune ISA から Cisa。

## 命令の回帰テスト

[登録テスト](Cerune.test.toml)では、内蔵 ROM の表示、16 種類の命令を保存したときの 64 バイト、ファイル名を省いたときの案内を照合します。

[比較スクリプト](scripts/check_cpu.py)は一時フォルダでボタンの ROM を作り、独立に用意した 32 バイトと比較します。その後、31 種類の ROM を HIR・MIR・SSA・VM で実行します。通常の出力と観測中の出力を照合し、実行した命令の順番、レジスタ、スタック、停止理由を調べます。

`ram_sweep` は RAM の全16番地を読みます。番地 `i` の初期値は 0、`STORE` の後は `i + 1`、`PUSH` の後は `i + 2` です。最後に表示するのは番地 0 の値 2 だけなので、各 `LOAD` の直後のレジスタも照合します。

`MOVI`、加減算、ビット演算では、命令を実行する直前の値から次のレジスタとフラグを求めます。例えば `buttons` の3命令目は `3 XOR 6` で 5 を書き込み、Zero と Carry を両方クリアします。次の命令で同じレジスタに別の値を書き込んでも、この時点での誤りが分かります。

比較側でも 16 語の RAM を用意し、命令を 1 つずつたどります。`shared_stack` では `CALL` が RAM の 15 番に戻り先の 7 を書き、`LOAD` がその値を読みます。続く `STORE` で 8 に書き換えると、`RET` は 8 番へ戻ります。途中で誤った値を読み出しても、出力まで待たずに、その命令の位置で検出できます。

`JZ` は Zero の値を読んで次の命令を選びます。分岐したときも次の行へ進んだときも、8個のレジスタ、SP、Zero、Carry は直前の値を保ちます。`JMP`、`STORE`、`OUT`、停止時にもこの4項目を調べます。全経路が同じ誤った値を返した場合も検出できます。

| 試す動作 | 確認する結果 |
| --- | --- |
| 5 命令の ROM で 3 番を呼び出す | 0 → 3 → 4 → 1 → 2 の順で実行し、4660 を表示 |
| 2 命令の ROM で 2 番を呼び出す | 先に出した 0 を残し、SP が 16 のまま停止 |
| 0 番を繰り返し呼び出す | 16 回目で満杯になり、17 回目に停止 |
| 先頭から 65,535 番へ飛ぶ | 最後の `HALT` まで 2 ステップ |
| 1 命令だけの ROM で 1 番へ飛ぶ | 最後の `after.pc` は 1。次の読取りで `pc out of range` に続いて 1 を表示 |
| 100 命令目に `HALT` を置く、または 0 番に戻り続ける | 前者は正常に停止。後者は `after.pc` が 0 のまま 100 回で上限に到達 |
| 加減算とビット演算を続ける | 桁上がり、桁借り、Zero と Carry の変化を毎回照合 |

```sh
python -B -m unittest discover -s tests -v
python -B scripts/check_cpu.py --binary cerune
```

[GitHub Actions](.github/workflows/project.yml) では Linux 向けにリンクした `rom` も `--native` で比較に加えます。作成済みの実行ファイルで同じ ROM を動かす場合は `./rom --cerune-runtime-v1 --file-root roms -- buttons.rom --trace` と指定します。
