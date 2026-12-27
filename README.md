# Cisa

自作言語でCPUを作ってみたくなった。  
なんだかよく分からないけど、Ceruneに `emit-fpga` を作っても面白いかもしれないという話がある（ほんとうか？）  

ただ、いきなりFPGAに行ってもなにが必要なのか分からないので、まずはCeruneで仮想CPUを泥臭く実装してみることにした。  

そのためにCPU、命令セット、メモリ、スタック、I/Oあたりを実際に作っていくことで、DogfoodingでCeruneにはなにが足りないのかを確認できるはず、という考え方をしています。


## 現在地

いまのCisaは、32bit固定長命令を実行する小さな仮想CPUです。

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

Program Counterはまだbyte addressではなく、ROM上の命令番号をそのまま持っています。

RAMも現在はbyte-addressedではなく、`u32` のword-addressed memoryです。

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

新たに押されたのは左端のボタンです。この例は [CPU のソース](src/cpu.ceru) で組み立てる命令を読みやすく表記したものです。`AND r2, r2, r1` のように同じレジスタを指定したときは、書込み前の値で計算します。3 命令とも、32 ビットの結果が 0 のときだけ Zero を立てます。Carry は常に 0 になります。状態が変わったときだけ処理するには、`XOR` の直後の `JZ` で変化がない場合を飛ばせます。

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

現在のテストROMでは、stackのLIFO動作を確認しています。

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

現在のROMはLIFO検証とネストしたCALL / RETの両方を実行します。期待する出力は次の通りです。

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
│  └─ ROM image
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

[検査スクリプト](scripts/check_cpu.py)がデモ用の17命令のROMを一時フォルダに複製し、指定した命令だけを入れ替えます。各例を HIR・MIR・SSA・VM で実行し、終了コード、標準出力、標準エラーを照合します。

| 試す動作 | 期待する表示 |
| --- | --- |
| 2段の呼出しから順に戻る | 20、10、12 を1行ずつ表示 |
| 17番の命令を呼ぶ | `call target out of range` |
| 0番を繰り返し呼ぶ | `stack overflow` |
| スタックが空のまま戻る | `stack underflow` |
| 17番を戻り先として取り出す | `return address out of range` |
| 2 回の入力からボタンの状態を調べ、結果が 0 のときだけ分岐する | 2、14、12、0、10 |
| 減算後に 32 ビット全体を演算し、Carry が立った時点の次の命令番号も表示する | 3、4、4294967289、7、4294967295、10、4294967294 |
| 命令の各レジスタ番号に 8 や 255 を指定する | 2、11、2 |
| `0 − 1`、`0xffffffff + 1`、`1 + 1`、`1 − 1` の順に計算する | 結果、Zero、Carry を順に表示。`1 + 1` では `2`、`false`、`false` に戻る |

~~~sh
python -B -m unittest discover -s tests -v
python -B scripts/check_cpu.py --binary cerune
~~~

[GitHub Actions](.github/workflows/project.yml) では登録アプリの試験と同じ Cerune を使います。デモの命令数や並びを変えるときは、[命令を差し替える試験](tests/test_check_cpu.py)も更新してください。
