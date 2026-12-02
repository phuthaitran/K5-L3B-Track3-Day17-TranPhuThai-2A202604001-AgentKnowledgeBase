# Báo cáo Lab Day 17 — Agent Knowledge Base

> Sao chép tệp này thành `REPORT.md` ở gốc repo. Tối đa 4 trang. Mỗi nhận định nên dẫn về một con số hoặc một câu hỏi cụ thể (`q11`, `q14`…).

**Họ tên:** Trần Phú Thái · **MSSV:** 2A202604001 · **Provider / model:** `LLM_PROVIDER=openai`, `MODEL_STRONG=gemini-3.8-flash`, `MODEL_FAST=gemini-3.5-flash-lite`

## 0. Đọc repo (mục 0.1)

1. Vì sao benchmark công bằng giữa các hệ thống? Token của các thread song song được cộng vào đâu?
Benchmark công bằng ở chỗ mọi hệ thống đều gọi chung chat(), nên dùng cùng client, model và giới hạn max_tokens; khác biệt chính là context được đưa vào. Cache cũng dùng khóa dựa trên model, system prompt, prompt và max_tokens; khi cache hit, token và độ trễ ban đầu vẫn được tính lại để kết quả rerun dễ so sánh.

Token từ các thread song song được cộng vào bộ đếm `Usage` của thread gọi `imap()`. Mỗi worker có bộ đếm riêng; khi xong, `imap()` gộp calls, token, latency và token theo tier vào bộ đếm của thread cha, dưới khóa đồng bộ. Trong benchmark, bộ đếm này thuộc ngữ cảnh xử lý câu hỏi hiện tại.

2. Metadata của một trang trong `data/raw/`; `prev/next`, `links`, `symbols` dùng ở phần nào?
Mỗi trang markdown trong data/raw/ có metadata:

- url, title, section
- prev, next: slug của trang trước/sau trong thứ tự điều hướng
- links: slug các trang tài liệu được liên kết
- symbols: tên API lấy từ anchor, ví dụ Chart.expand

Các trường này được lưu ở header YAML-like, phía trên nội dung markdown. prev/next và links được dùng trong phần xây knowledge graph: tạo cạnh NEXT và LINKS_TO. Agentic RAG cũng dùng links và next để tìm trang tiếp theo khi cần mở rộng bằng follow_links. symbols được dùng ở phần graph để tạo cạnh MENTIONS từ trang tới symbol và MEMBER_OF từ symbol tới object; chúng cũng giúp GraphRAG có thực thể API làm điểm bắt đầu mở rộng.

3. Các loại câu hỏi trong `questions.json`; loại nào bạn đoán flat RAG sẽ thua (ghi lại để đối chiếu ở mục 7)?

Có 25 câu hỏi, thuộc các loại:

- `single_hop` (13): thường trả lời từ một trang.
- `multi_hop` (4): cần kết hợp nhiều thông tin hoặc trang.
- `aggregation` (2): cần tổng hợp nhiều mục/đặc tính.
- `cross_component` (3): cần nối thông tin giữa các thành phần/tính năng.
- `conflict` (1): tài liệu có mâu thuẫn, cần nêu rõ thay vì chọn một phía.
- `unanswerable` (2): tài liệu không cung cấp câu trả lời, hệ thống nên từ chối đoán.

Tôi đoán flat RAG dễ thua nhất ở `multi_hop`, `cross_component`, `conflict` và `unanswerable`: flat RAG thường truy xuất một lượt, nên có thể thiếu trang để ghép thông tin hoặc đối chiếu mâu thuẫn; với câu không trả lời được, nó cũng dễ suy diễn thay vì abstain. `aggregation` cũng có thể khó nếu cần đủ các mục, nhưng không nhất thiết khó bằng các loại trên.
## 1. Khám phá corpus

| Section | Số trang |
|---|---|
| timeline-js | 24 |
| timeline-react | 21 |
| examples | 13 |
| features | 12 |
| installing | 10 |
| basics | 8 |
| best-practices | 7 |
| integrations | 6 |
| about | 5 |
| graph-nexus | 3 |
| site | 1 |

Trang dài nhất: `graph-nexus-timeline-js-api`
Trang ngắn nhất: `examples-teammessages`

Số cặp gần trùng: 17 cặp cùng chủ đề là `timeline-js-X` và `timeline-react-X`

Top symbol: 
| Symbol | Số trang |
|---|---|
| Chart.load | 12 |
| Chart.layout | 10 |
| Chart.foreground | 8 |
| Chart.setProperties, Chart.options, Chart.expand, Chart.merge, Graph.neighbours | 6 mỗi symbol |
| Chart.serialize, Chart.filter, Chart.export, Chart.show, Chart.getItem, GraphNexus.create, TimeBarEvents | 5 mỗi symbol |

Nhận xét (2–4 câu): đặc điểm nào làm chunk-level retrieval khó?
Đặc điểm lớn nhất khiến chunk-level retrieval khó vì nội dung của các trang JS có trùng 1 phần với các trang React, dẫn đến có nhiều chunk trùng nhau, dẫn tới việc trả lời nhầm API JS và React. Ngoài ra, thông tin được rải ở nhiều trang, nhất là về `Chart.load` và `chart.layout()`, dẫn tới việc 1 chunk đơn lẻ không chứa đầy đủ câu trả lời.

## 2. Chunking, BM25, flat RAG

Thống kê chunk: `fixed` (1200 ký tự, overlap 200) cho 499 chunk, trung vị 1200 ký tự; `heading` cho 808 chunk, trung vị 386 ký tự, dài nhất 3578 ký tự (một code block không được cắt đôi).

Retrieval chỉ dùng BM25 (`EMBED_MODEL` tắt), top-6 chunk, chạy trên cả 23 câu có gold (q24, q25 là unanswerable). Ô ghi `số gold trúng / tổng gold (hạng của trang gold đầu tiên)`:

| Câu hỏi | Gold page | `fixed` top-6 có gold? | `heading` top-6 có gold? |
|---|---|---|---|
| q01 (single_hop) | integrations-webgl | 1/1 (#1) | 1/1 (#1) |
| q06 (multi_hop) | graph-centrality, self-links | 2/2 (#2) | 2/2 (#1) |
| q07 (aggregation) | graph-centrality | 1/1 (#1) | 1/1 (#2) |
| q09 (cross_component) | basics-combos, basics-map-mode | 1/2 (#2) | 1/2 (#1) |
| q10 (cross_component) | basics-map-mode, features-3d-view | 1/2 (#3) | 1/2 (#1) |
| q11 (conflict) | about-security, features-pdf-export, third-party-libraries | 2/3 (#2) | 3/3 (#1) |
| q13 (single_hop) | timeline-js-migration | 1/1 (#2) | 1/1 (#1) |
| q14 (cross_component) | timeline-js-migration, timeline-react-migration | 2/2 (#1) | 2/2 (#1) |
| q18 (multi_hop) | about-deprecation-process, installing-upgrading | 1/2 (#2) | 1/2 (#3) |
| q23 (multi_hop) | about-performance, basics-combos, basics-layout-basics | 3/3 (#1) | 3/3 (#1) |
| Tổng 23 câu | | có gold: 23/23 · recall TB 0.92 · gold ở #1: 17/23 | có gold: 23/23 · recall TB 0.93 · gold ở #1: 21/23 |

Chạy end-to-end flat RAG (cùng `generate()`, chỉ đổi `strategy=`) trên 3 câu khó:

| Câu | `fixed` | `heading` |
|---|---|---|
| q09 | Đúng (combo đóng khi sang map, mở lại khi về), ~1835 token ngữ cảnh | Đúng, ~1779 token |
| q10 | Sai: "The documentation does not cover this." dù trang `features-3d-view` có ở hạng 3, ~1834 token | Đúng: "Map mode is always 2D, `view3d` is ignored", ~952 token |
| q11 | Chỉ nêu phía PDFKit, câu trả lời bị cắt giữa chừng, không có trang `pdf-export` | Lấy đủ cả 3 trang gold nhưng vẫn chỉ nêu phía PDFKit, không phát hiện mâu thuẫn, ~876 token |

Nhận xét: ở mức "có gold trong top-6" hai chiến lược hoà (23/23), vì corpus nhỏ và câu hỏi chứa từ khoá khá đặc thù. Khác biệt nằm ở thứ hạng và độ sạch ngữ cảnh: `heading` đưa trang gold lên hạng 1 ở 21/23 câu so với 17/23, và với cùng k=6 thì ngữ cảnh ngắn hơn gần một nửa (q10: 952 so với 1834 token) vì mỗi chunk chỉ là một section. Ở q10, chunk `fixed` chứa câu trả lời bị lẫn giữa nhiều nội dung khác nên model từ chối trả lời, còn chunk `heading` "3D View > Limitations" (nơi ghi map mode luôn 2D) đứng hạng 1 và được trả lời đúng. q11 cho thấy giới hạn của flat RAG: dù recall 3/3, generator vẫn chọn một phía thay vì nêu mâu thuẫn, nên recall cao chưa đủ để đúng câu `conflict`.

Vì sao breadcrumb và tokenizer tách `camelCase` giúp BM25?

- Breadcrumb (`PDF Export > Dependencies`) chèn tiêu đề trang và tiêu đề section vào mọi chunk. Một section như "Dependencies" có thân chỉ là "None. The PDF writer is built into Nexus…" sẽ không chứa từ "PDF export"; nhờ breadcrumb, chunk này vẫn khớp các token `pdf`, `export`, `dependencies` của câu hỏi, và vì chunk ngắn nên chuẩn hoá độ dài của BM25 (`b=0.75`) cho nó điểm cao. Breadcrumb cũng giúp phân biệt các trang gần trùng như `timeline-js` và `timeline-react` (q14), vì tiêu đề trang khác nhau nằm ngay trong chunk.
- Tokenizer tách camelCase / dotted name: tài liệu viết `GraphNexus.webGLSupport()`, còn người hỏi viết "check WebGL support". Tokenizer sinh ra cả `graphnexus.webglsupport`, `webglsupport` lẫn `web`, `gl`, `support`, nên câu hỏi tự nhiên vẫn khớp được tên API (q01: chunk "How to check if your environment supports WebGL" đứng #1). Ngược lại, khi câu hỏi chứa đúng tên API (`setMapMode`, `selfLinks`), token đầy đủ hiếm nên có idf cao và kéo đúng trang lên đầu.

## 3. Agentic loop

Cài đặt: search ban đầu lấy top-4 chunk `heading`, judge dùng `MODEL_FAST`, `max_steps=4`, evidence cắt ở 14 000 ký tự. Judge trả JSON lỗi hoặc `action` lạ thì fallback về `answer`, và `sufficient=true` luôn ép `action=answer`. Vòng lặp dừng khi (1) judge chọn `answer`, (2) hành động không thêm evidence mới (kẹt), hoặc (3) hết `max_steps`. Chạy trên cả 25 câu:

| Câu | Số bước | Chuỗi hành động | Dừng vì |
|---|---|---|---|
| q01 (dừng ngay bước 1) | 1 | `search(question)` → judge: `sufficient=true` → `answer` | Đủ ngữ cảnh: chunk `WebGL > How to check…` đã chứa `GraphNexus.webGLSupport()`; trả lời đúng |
| q07 (phải `follow_links`) | 3 | `follow_links(graph-nexus-features-graph-centrality)` (+1 mục) → `open_page(graph-nexus-features-graph-centrality)` (+1 mục) → `answer` | Đủ ngữ cảnh sau khi mở cả trang centrality (snippet ban đầu không nêu đủ cả 3 measure) |
| q24 (unanswerable) | 2 | `search("commercial license cost")` (+1 chunk không liên quan) → `search("pricing")` (+0) | Kẹt (không có evidence mới), `sufficient=false` → "The documentation does not cover this." |
| q25 (unanswerable) | 1 | `search("Svelte")` (+0) | Kẹt ngay bước 1, `sufficient=false` → "The documentation does not cover this." |

Phân bố trên 25 câu: 22 câu dừng ngay bước 1 với `sufficient=true`, 1 câu (q07) cần 3 bước, 2 câu unanswerable dừng vì kẹt. Không câu nào chạm `max_steps`.

Agentic tốn thêm bao nhiêu lời gọi LLM / token so với flat?

| Trung bình / câu (25 câu) | flat | agentic | chênh lệch |
|---|---|---|---|
| Lời gọi LLM | 1.00 | 2.12 | +1.12 (+112%) |
| Token vào | 1 051 | 1 842 | +791 (+75%) |
| Token ra | 48 | 72 | +24 |
| Thời gian trong LLM (s) | 4.86 | 5.62 | +0.76 |

Phần lớn chi phí thêm là một lời gọi judge (model fast, rẻ hơn strong) cho mỗi câu, kể cả câu dễ. Câu tốn nhất là q07: 4 lời gọi, 5 177 token vào, gấp khoảng 4,4 lần flat (1 175), vì `open_page` đưa nguyên trang vào ngữ cảnh.

Nhận xét:
- Trên corpus này agentic gần như không tăng recall. Judge kết luận "đủ" ở bước 1 với 22/25 câu, kể cả những câu chỉ có 1/2 trang gold (q09, q10, q18). Lý do là một trang thường đã đủ để trả lời có vẻ đầy đủ.
- q11 (conflict): judge báo `sufficient=true` ngay, dù prompt dặn "tìm trang thứ hai xác nhận hoặc phủ định". Search ban đầu chỉ lấy top-4 nên trang `features-pdf-export` (phía "không cần thư viện") không có trong evidence (recall 2/3, flat k=6 được 3/3). Agentic vì thế bỏ sót mâu thuẫn. Judge model fast quá dễ dãi, đây là điểm yếu chính của vòng lặp.
- Lợi ích rõ nhất là ở câu unanswerable: q24/q25 có tín hiệu `sufficient=false` rõ ràng để selective generation (từ chối có căn cứ), thay vì chỉ dựa vào generator tự từ chối như flat. Ở lần chạy này flat cũng từ chối đúng cả hai câu.
- Như Pi-Serini gợi ý, trước khi thêm embedding nên thử tăng `k` của search ban đầu (4 → 6) hoặc làm judge chặt hơn với câu dạng "does X need Y".

## 4. Compiled wiki

Cài đặt: ghi chú trang bằng `MODEL_FAST` (topic lọc theo tập đóng 22 `TOPICS`; nếu không còn topic hợp lệ thì gán `examples` cho trang ví dụ, còn lại `getting-started`), phát hiện trùng bằng Jaccard trên shingle 5 từ (ngưỡng 0.5, chỉ so trang khác section), biên dịch mỗi topic bằng `MODEL_STRONG` với facts gắn nguồn `[slug]` cộng tối đa 15 facts liên quan từ trang khác.

Kết quả build (lần 2, xem ghi chú cuối mục): 110 trang → 621 facts, 22 trang wiki (+ `index.md`, `_lint.md`). Phát hiện 16 trang gần trùng, tất cả là `graph-nexus-timeline-react-*` → `graph-nexus-timeline-js-*`. Cặp `timeline-*-migration` không bị gộp vì nội dung thật sự khác nhau, nên q14 vẫn còn đủ 2 nguồn. Topic lớn nhất là `timeline-component`, nhỏ nhất `troubleshooting` và `timeline-migration`.

- Dòng `CONFLICT:` tìm được (trích nguyên văn) và kết quả kiểm tra trên trang gốc: `grep -l CONFLICT data/wiki/*.md` ra 9 trang chủ đề (cộng `_lint.md`), tổng 11 dòng trong `_lint.md`. Gộp các dòng lặp lại (cùng một mâu thuẫn xuất hiện ở nhiều topic), có 7 mâu thuẫn khác nhau:

| # | Dòng `CONFLICT:` (rút gọn từ `_lint.md`) | Topic | Kiểm tra trên trang gốc | Kết luận |
|---|---|---|---|---|
| 1 | "The PDF export writer is described as built-in and requiring no extra dependencies or installations [graph-nexus-features-pdf-export] vs PDF export uses PDFKit and can also use SVG-to-PDFKit [graph-nexus-integrations-third-party-libraries]" | `export` | `features-pdf-export` mục Dependencies: "None. The PDF writer is built into Nexus, so there is nothing extra to install…"; `third-party-libraries`: "PDF export uses PDFKit and can also use SVG-to-PDFKit"; `about-security`: "Using PDF chart export requires importing PDFKit…" | Mâu thuẫn thật (chính là q11) |
| 2 | "Graph Nexus default rendering mode is 'auto' [graph-nexus-about-performance] vs WebGL is the default graphics rendering method [graph-nexus-basics-architecture] [graph-nexus-integrations-webgl]" | `rendering-performance`, `combos`, `data-loading` | `about-performance`: "We recommend leaving Nexus in its default 'auto' mode"; `basics-architecture`: "WebGL (default)"; `integrations-webgl`: "Nexus 3.5 and later use WebGL by default" | Mâu thuẫn thật (lặp ở 3 topic; ở `combos`/`data-loading` là lạc chủ đề, do facts liên quan được kéo vào) |
| 3 | "Nexus source code must be obscured … bundle-size padding (at least 20% larger) … [graph-nexus-best-practices-obfuscation-requirements] vs Graph Nexus ships readable ES-module source and does not require obfuscation … [graph-nexus-timeline-js-obfuscation-requirements]" | `dependencies-security` | `best-practices-obfuscation-requirements`: "The final file containing Nexus is at least 20% larger…"; `timeline-js-obfuscation-requirements`: "Graph Nexus ships readable ES-module source and does not require obfuscation…" | Mâu thuẫn thật, ở hai section khác nhau nên flat RAG khó thấy cùng lúc |
| 4 | "Nexus source code is obfuscated and minified before distribution [graph-nexus-about-security] vs Graph Nexus ships readable ES-module source … [graph-nexus-timeline-js-obfuscation-requirements]" | `dependencies-security` | `about-security`: "Source code is obfuscated and minified before distribution" | Mâu thuẫn thật (mới phát hiện ở lần build 2) |
| 5 | "Nexus does not depend on third-party libraries … has no runtime dependencies … vs Nexus includes extra dependencies for map mode and PDF export [graph-nexus-installing-using-graph-nexus-with-webpack] and requires importing Leaflet as a third-party plugin for map mode [graph-nexus-about-security]" | `getting-started`, `map-mode`, `build-typescript` | `basics-architecture` tự nói "The only features requiring third-party plugins are optional to use"; `with-webpack`: "Nexus also includes extra dependencies for map mode and PDF export"; `site`: Leaflet "ships inside the package" | Một phần đúng: "không phụ thuộc runtime" vs "plugin tuỳ chọn" không mâu thuẫn; mâu thuẫn thật là Leaflet phải import hay có sẵn trong package |
| 6 | "Nexus does not define global variables [graph-nexus-basics-architecture] vs the CommonJS/UMD module defines a `GraphNexus` global variable … [graph-nexus-installing-importing-graph-nexus, …]" | `getting-started` | `basics-architecture`: "Nexus doesn't … define global variables"; `installing-graph-nexus`: bản UMD "defines a global `GraphNexus`" | Dương tính giả / mâu thuẫn yếu: bản UMD cho script tag luôn cần một namespace toàn cục (ESM vs UMD), không phải tài liệu sai |
| 7 | "Graph Nexus React data prop reloads data using `load()` whenever the object reference changes [graph-nexus-integrations-react-reference] vs The Graph Nexus React wrapper calls `set(data)` when data changes [graph-nexus-timeline-react-state-management]" | `frameworks` | `react-reference`: `data` "reloaded with load() whenever the object reference changes"; `timeline-react-state-management`: "The wrapper calls `set(data)` when data changes" | Dương tính giả: một bên là wrapper React của Chart (`load()`), bên kia là wrapper của Timeline (`set()`); hai component khác nhau |

Đánh giá: 4/7 mâu thuẫn là thật, 1 đúng một phần, 2 là dương tính giả. Precision ở mức mâu thuẫn khoảng 57–64% (tính hay không tính trường hợp đúng một phần). Mâu thuẫn quan trọng nhất cho benchmark (PDF, q11) được tìm ra. Hỏi thử `python -m kb.compile_wiki --ask "Does PDF export need a third-party library?"` thì wiki trả lời "The sources contradict each other on this point…" và trích đủ hai phía, trong khi flat (cả `fixed` và `heading`) và agentic ở mục 2–3 đều chỉ nêu phía PDFKit. Lợi thế này đến từ việc mâu thuẫn đã được "biên dịch sẵn" vào trang wiki, chứ không phải lúc hỏi mới phải phát hiện.

- Chi phí index wiki (`out/index_costs.json`): 132 lời gọi (110 fast ghi chú trang + 22 strong biên dịch topic), 180 893 token vào / 42 654 token ra, 612 giây LLM (tổng thời gian các lời gọi; chạy với 4 worker), ước tính $0.352 theo bảng giá trong `config.PRICE`. Phần lớn chi phí là 22 lời gọi strong, vì mỗi lời gọi biên dịch đưa vào toàn bộ facts của topic.

## 5. Knowledge graph

Đồ thị đầy đủ (`python -m kb.graph_build`): 740 node / 3 012 cạnh. Chỉ lớp (a)+(c) (`--no-llm`): 398 node / 1 398 cạnh (RELATED chỉ có 156 cạnh vì chỉ dựa vào `MENTIONS`).

| Loại node / quan hệ | Số lượng | Lớp |
|---|---|---|
| Node `Page` / `Section` / `Symbol` / `Object` | 110 / 11 / 266 / 11 | deterministic |
| Node thực thể LLM (`ent:`): `Option` 118, `Feature` 67, `Method` 48, `Value` 35, `Event` 27, `Library` 25, `Component` 13, `Mode` 9 | 342 | llm |
| `MENTIONS` (page → symbol) | 434 | deterministic |
| `LINKS_TO` | 347 | deterministic |
| `MEMBER_OF` (symbol → object) | 256 | deterministic |
| `IN_SECTION` | 110 | deterministic |
| `NEXT` | 95 | deterministic |
| `CONFIGURED_BY` 198, `PART_OF` 141, `REQUIRES` 62, `DEFAULT_IS` 55, `ALTERNATIVE_TO` 31, `IGNORES` 23, `INCOMPATIBLE_WITH` 19, `REPLACED_BY` 16 | 545 | llm |
| `MENTIONED_IN` (entity → page) | 705 | derived |
| `RELATED` (page ↔ page, có `weight`) | 520 | derived |

99/545 cạnh LLM được nối vào node `sym:` có sẵn (trùng tên API sau `canon()`), còn lại tạo node `ent:` mới. Lớp LLM nhờ vậy làm `RELATED` tăng từ 156 lên 520 cạnh. Chi phí index graph (`out/index_costs.json`): 110 lời gọi strong, 123 485 token vào / 43 399 token ra, ≈ $0.68, 1 587 giây LLM. Tức khoảng gấp đôi wiki ($0.315), vì mọi lời gọi đều dùng model strong.

- Tỉ lệ triple bị loại: sai ontology 0%, sai evidence 0% (0/545 item thô; không có head/tail rỗng, không có kiểu thực thể lạ cần ép về `Feature`). Model strong tuân thủ ontology đóng rất tốt, còn 15 trang (chủ yếu trang `examples-*`) model chủ động trả `[]`. Tuy vậy, bộ lọc evidence khá lỏng: chỉ 382/545 (70%) evidence là chuỗi con chính xác của trang, 163/545 (30%) chỉ qua nhờ ngưỡng ≥ 70% từ trùng. Ví dụ là các trích dẫn bị model "ghép" bằng dấu `...` từ hai chỗ khác nhau trong trang (`About node styles ... Custom shaped nodes: …`).
- 3 triple hữu ích nhất:
  1. `view3d —INCOMPATIBLE_WITH→ map mode` [features-3d-view], evidence "Map mode is always 2D: view3d is ignored while a map is shown." Đây chính là đáp án q10, câu mà flat `fixed` trả lời sai ở mục 2.
  2. `PDF chart export —REQUIRES→ PDFKit` [about-security] (và `PDF export —REQUIRES→ PDFKit` [integrations-third-party-libraries]). Trang `features-pdf-export` chỉ sinh ra các triple `CONFIGURED_BY`/`IGNORES`/`ALTERNATIVE_TO`. Ontology không có quan hệ nào diễn tả "không cần phụ thuộc", nên ý "Dependencies: None" không thành triple. GraphRAG chỉ thấy được mâu thuẫn q11 nếu đoạn văn của trang này cũng được đưa vào ngữ cảnh (Part 6c).
  3. `EigenCentrality —IGNORES→ direction` [features-graph-centrality], evidence "Link direction does not affect eigencentrality calculations." Đây là phần khó nhất của q07 (aggregation), được lưu thành một fact nguyên tử.
- 1 triple sai lọt qua bộ lọc, và vì sao lọt: `WebGL —REQUIRES→ GraphNexus.webGLSupport` [integrations-webgl], evidence "To check if your device meets the minimum requirements for WebGL, run GraphNexus.webGLSupport()." Câu trích là thật nên `evidence_ok` cho qua, và `REQUIRES` có trong ontology, nhưng quan hệ thì sai: `webGLSupport()` chỉ là hàm kiểm tra hỗ trợ, WebGL không phụ thuộc vào nó. Bộ lọc chỉ kiểm tra câu trích có tồn tại, không kiểm tra câu trích có ủng hộ quan hệ hay không. Cùng trang còn có `WebGL —DEFAULT_IS→ WebGL` (vòng tự thân vô nghĩa; cả đồ thị có 4 cạnh LLM tự vòng). Ngoài ra còn lỗi entity resolution: `Leaflet` và `Leaflet.js`, `pdfkit.standalone.cjs` và `PDFKit` thành các node khác nhau.

## 6. GraphRAG

Cài đặt: seed là các node Symbol/Entity có nhãn xuất hiện trong câu hỏi (khớp nhãn dài trước, nguyên từ, nhãn một từ phải ≥ 4 ký tự) cộng 3 trang BM25 đầu. BFS 2 bước theo cả cạnh vào và ra, bỏ `IN_SECTION`/`NEXT`/`MEMBER_OF`, không đi xuyên node có bậc > 40 (đồ thị có 28 hub như vậy, lớn nhất `page:graph-nexus-api-signatures` bậc 196, `page:graph-nexus-basics-map-mode` 111, `ent:timeline` 83). Ngữ cảnh gồm tối đa 40 fact và 6 passage.

Hai chỉnh sửa so với cách làm trong đề, rút ra từ ablation trên 23 câu có gold (chỉ đo retrieval, recall tính trên trang được gắn passage):

| Cấu hình | Recall trang passage | Node subgraph TB | Token ngữ cảnh TB |
|---|---|---|---|
| Theo đề (passage xếp theo số fact trích dẫn) | 0.72 | 201 | 2 746 |
| + bỏ nhãn quá phổ biến làm seed | 0.72 | 185 | 2 740 |
| + cộng điểm BM25 khi xếp passage (cấu hình cuối) | 0.92 | 185 | 2 672 |
| Cấu hình cuối nhưng bỏ hub cut-off | 0.88 | 384 | 2 635 |
| Tham chiếu: flat top-6 chunk | 0.93 | – | – |

1. Bỏ seed quá chung chung: nhãn có mọi token xuất hiện trong > 30% chunk thì không làm seed. Thực tế chỉ loại `ent:nexus` (tên sản phẩm, có trong 52% chunk). Subgraph TB giảm từ 201 xuống 185 node.
2. Xếp passage = số fact trích dẫn + 3 × điểm BM25 chuẩn hoá: nếu chỉ đếm fact, các trang có nhiều cạnh LLM (`api-signatures`, `graph-nexus`) chiếm hết 6 chỗ, còn trang BM25 tốt nhất (thường là trang gold) bị đẩy ra. Thay đổi này tăng recall từ 0.72 lên 0.92.

So với flat (cấu hình cuối): graph hơn flat ở q09 và q10 (cross_component; recall 1.0 so với 0.5, vì đi theo cạnh từ `map mode` tới `basics-combos` / `basics-map-mode`), và kém ở q11 (0.67 so với 1.0), q14, q17 (0.5 so với 1.0).

- q11: trang nào lọt vào subgraph? So với top-6 của flat:
  - Seed: `ent:pdf export` + 3 trang BM25 (`integrations-third-party-libraries`, `about-security`, `basics-architecture`). Subgraph có 82 node / 203 cạnh / 29 trang, chứa cả 3 trang gold.
  - Facts xếp đầu đều về PDF: `PDF export -[CONFIGURED_BY]-> Chart.export [features-pdf-export]`, `PDF export -[REQUIRES]-> pdfkit.standalone.cjs [installing-upgrading]`… Có 5 fact nhắc tới PDFKit.
  - 6 passage được chọn: `features-pdf-export`, `features-chart-export`, `graph-nexus`, `basics-map-mode`, `basics-architecture`, `integrations-third-party-libraries`, tức 2/3 trang gold. `about-security` chỉ góp mặt qua fact `PDF chart export -[REQUIRES]-> PDFKit`.
  - Top-6 của flat: `integrations-third-party-libraries`, `about-security`, `basics-architecture`, `graph-nexus`, `features-chart-export`, `features-pdf-export`, đủ 3/3 trang gold.
  - Kết quả: cả flat, graph và hybrid đều trả lời "Yes, PDF export requires PDFKit" và không nêu mâu thuẫn. Graph và hybrid còn thêm chi tiết đúng từ `installing-upgrading` (`pdfkit.standalone.cjs`). Nguyên nhân: passage được lấy từ trang `features-pdf-export` là mục Introduction, không phải Dependencies ("None. The PDF writer is built into Nexus…"). Mục Dependencies không chứa từ "third-party" hay "library" nên BM25 không chọn nó, và ontology cũng không có quan hệ biểu diễn ý "không cần phụ thuộc" (mục 5). Phía "không cần thư viện" vì vậy không có trong ngữ cảnh. Chỉ wiki (mục 4), nơi mâu thuẫn đã được biên dịch sẵn, trả lời đúng q11.
- Bỏ hub cut-off thì sao (số node, chất lượng câu trả lời):
  - Subgraph tăng gấp đôi: TB 185 lên 384 node; với q11 là 82 node/203 cạnh/29 trang lên 184 node/450 cạnh/77 trang. Lý do là BFS đi xuyên các trang "tổng hợp" như `basics-map-mode` (bậc 111) và `api-signatures` (bậc 196), vốn nối tới hầu hết mọi thứ.
  - Ngữ cảnh không dài hơn (vẫn bị giới hạn 40 fact / 6 passage), nhưng recall giảm từ 0.92 xuống 0.88, vì có thêm nhiều trang ít liên quan cạnh tranh chỗ passage.
  - Với q11, câu trả lời gần như giống hệt (vẫn chỉ nêu phía PDFKit), nhưng phải duyệt gấp đôi số node.
  - Kết luận: hub cut-off không làm mất thông tin hữu ích mà giữ subgraph tập trung. Lợi ích chủ yếu là giảm nhiễu và chi phí duyệt, không phải tăng độ chính xác trên câu này.


## 7. Benchmark

Chạy `python -m kb.benchmark`: 6 hệ thống × 25 câu = 150 lượt, 0 lỗi. Generator và judge đều là `gemini-3.8-flash`. Bảng chính từ `out/benchmark.md`:

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 30% | 0% | 12.98 | 1.0 | 41 / 123 | 0.0013 | 0 |
| flat | 92% | 93% | 5.52 | 1.0 | 1051 / 82 | 0.0029 | 0 |
| agentic | 90% | 92% | 6.47 | 2.1 | 1842 / 98 | 0.0024 | 0 |
| wiki | 62% | 96% | 6.51 | 1.0 | 2087 / 57 | 0.0047 | 0 |
| graph | 82% | 90% | 4.85 | 1.0 | 2958 / 72 | 0.0066 | 0 |
| hybrid | 90% | 98% | 6.91 | 1.0 | 3086 / 74 | 0.0069 | 0 |

Accuracy theo loại câu:

| type | closed_book | flat | agentic | wiki | graph | hybrid |
|---|---|---|---|---|---|---|
| aggregation (n=2) | 25% | 75% | 100% | 50% | 100% | 100% |
| conflict (n=1) | 0% | 50% | 50% | 100% | 50% | 50% |
| cross_component (n=3) | 50% | 100% | 100% | 33% | 67% | 100% |
| multi_hop (n=4) | 12% | 88% | 88% | 62% | 62% | 88% |
| single_hop (n=13) | 38% | 96% | 88% | 62% | 88% | 88% |
| unanswerable (n=2) | 0% | 100% | 100% | 100% | 100% | 100% |

Chi phí index một lần: wiki 132 lời gọi, 180 893 / 42 654 token, $0.352; graph 110 lời gọi, 123 485 / 43 399 token, $0.681.

Khoảng tin cậy 95% cho hiệu accuracy (bootstrap 1 000 lần, lấy mẫu lại 25 câu có hoàn lại, seed 17):

| So sánh | Hiệu | 95% CI | Kết luận |
|---|---|---|---|
| flat − closed_book | +62 pp | [+50, +74] | có ý nghĩa |
| flat − wiki | +30 pp | [+10, +48] | có ý nghĩa |
| agentic − wiki | +28 pp | [+6, +48] | có ý nghĩa |
| hybrid − wiki | +28 pp | [+10, +48] | có ý nghĩa |
| flat − graph | +10 pp | [−2, +22] | chứa 0: chưa đủ bằng chứng |
| hybrid − graph | +8 pp | [0, +20] | chạm 0: chưa đủ bằng chứng |
| flat − agentic | +2 pp | [−6, +12] | chứa 0 |
| flat − hybrid | +2 pp | [−4, +10] | chứa 0 |

Với 25 câu, một câu chiếm 4 pp. Chỉ những chênh lệch khoảng ≥ 25 pp mới chắc chắn có ý nghĩa: retrieval so với closed-book, và nhóm flat/agentic/hybrid so với wiki. Flat, agentic, hybrid và graph không phân biệt được với nhau trên bộ câu hỏi này.

1. Hệ thống thắng ở từng loại câu, và vì sao (1–2 câu cụ thể làm dẫn chứng):
   - single_hop → flat (96%): câu hỏi gọi đúng tên API/tính năng nên BM25 trên chunk `heading` đã đủ. Ví dụ q13: flat liệt kê đủ các API bị bỏ ở Timeline 2.0, còn agentic lại từ chối ("does not cover") dù đã có cả 2 trang gold (recall 1.0), nên chỉ được 0.
   - aggregation → agentic / graph / hybrid (100%), flat chỉ 75%. Ví dụ q07: flat chỉ nêu PageRank và EigenCentrality, bỏ sót betweenness (0.5). Agentic `follow_links` rồi `open_page` mở cả trang centrality (mục 3), graph có sẵn fact `EigenCentrality -[IGNORES]-> direction`, nên cả hai được 1.0.
   - cross_component / multi_hop → flat = agentic = hybrid (100% / 88%). Graph thuần thua ở q14 và q17: cả hai câu graph đều trả lời "does not cover" vì passage rơi vào các trang Timeline khác (q14 recall 0). Hybrid sửa được nhờ thêm chunk BM25.
   - conflict → wiki (100%), là hệ thống duy nhất nêu được mâu thuẫn PDF ở q11, vì mâu thuẫn đã được biên dịch thành dòng `CONFLICT:` trong bài `export`. Mọi hệ thống khác đều chọn phía PDFKit (0.5), dù flat có đủ 3/3 trang gold.
   - unanswerable → hoà (100% trừ closed_book): mọi hệ thống có retrieval đều từ chối đúng ở q24/q25.
   - Dự đoán ở mục 0.3 (flat thua ở multi_hop/cross_component/conflict/unanswerable) chỉ đúng với `conflict`. Corpus nhỏ, câu hỏi nêu đúng thuật ngữ, nên flat k=6 đã lấy đủ trang cho các loại còn lại.
2. Recall có giải thích được accuracy không? Trường hợp recall cao mà vẫn sai:
   - Recall giải thích phần dưới, không giải thích phần trên. Khi recall < 1, accuracy giảm rõ, rõ nhất ở graph (0.25 trên 4 câu, so với 0.92 khi recall = 1). Nhưng recall cao không bảo đảm đúng.
   - Wiki có recall cao nhất nhóm (96%) mà accuracy chỉ 62%. Recall của wiki đo các slug được trích dẫn trong bài wiki, không đo nội dung. Bước nén (tối đa 10 fact/trang) làm mất chi tiết, nên có 7 câu answerable wiki trả lời "does not cover" dù trang gold được trích dẫn: q04, q09, q14, q15, q21, q22, q23. Ví dụ q21: bài wiki không giữ danh sách ngôn ngữ WebGL không hỗ trợ.
   - Recall = 1 mà vẫn sai ở các hệ thống khác: q11 (flat, hybrid; đủ trang nhưng chọn một phía), q12 (mọi hệ thống bỏ sót "export SVG instead", 0.5), q07 (flat), q13 (agentic từ chối nhầm), q03 (graph/hybrid nói tài liệu "không nêu" kiểu layout dù chunk có ghi force-directed), q19 (hybrid, câu trả lời bị cắt giữa chừng).
3. Điểm hoà vốn của wiki / graph (cách tính và kết quả):
   - Công thức: số câu hoà vốn = chi phí index ÷ (chi phí/câu của flat − chi phí/câu của hệ thống có index).
   - Kết quả: wiki tốn $0.0047/câu, graph $0.0066, hybrid $0.0069, đều đắt hơn flat ($0.0029) vì ngữ cảnh dài hơn (2–3K token so với 1K). Mẫu số âm nên không bao giờ hoà vốn về token.
   - Chi phí index tương đương khoảng 121 câu flat (wiki) và 233 câu flat (graph).
   - Lý do duy nhất để trả tiền index là chất lượng trên loại câu cụ thể: wiki là hệ thống duy nhất trả lời đúng câu `conflict`, và `_lint.md` là sản phẩm phụ có giá trị cho người viết tài liệu (4 mâu thuẫn thật, mục 4). Graph và hybrid không vượt flat có ý nghĩa thống kê.
   - Agentic rẻ hơn flat ($0.0024 so với $0.0029) dù tốn 2,1 lời gọi: lời gọi judge dùng model fast (rẻ ~20 lần), còn lời gọi strong chỉ nhận top-4 chunk thay vì top-6.
4. Kiểm tra tay 5 câu: đồng ý với judge 4/5:

   | Câu | Judge | Tôi chấm | Ghi chú |
   |---|---|---|---|
   | agentic q13 | 0 | 0 | từ chối dù có đủ trang gold |
   | flat q07 | 0.5 | 0.5 | thiếu betweenness |
   | wiki q11 | 1 | 1 | nêu đủ hai phía mâu thuẫn |
   | graph q03 | 0.5 | 0.5 | đúng "organic" nhưng nói tài liệu không ghi force-directed |
   | closed_book q08 | 1 | 0.5 | "throws an error (or logs a console error/warning)… or disables the map mode": đoán kèm phương án sai, theo `JUDGE_SYSTEM` phải là 0.5 |

   Thiên lệch có thể có khi judge cùng model với generator:
   - Tự ưu tiên: model chấm cao câu văn giống cách nó viết, đặc biệt các câu trả lời rào đón.
   - Dễ dãi với câu trả lời dài, tự tin: closed_book được 30% trên một SDK hư cấu, với 3 điểm 1.0 (q08, q10, q22) nhờ đoán đúng từ kiến thức chung về thư viện đồ thị. q08 cho thấy judge bỏ qua phần rào đón sai.
   - Ngược lại, judge khá nghiêm với câu "does not cover" (luôn 0) và với câu thiếu ý (0.5), nên thiên lệch chủ yếu làm tăng điểm closed_book và câu trả lời dài.

Giới hạn của kết quả:
- Cỡ mẫu: 25 câu, mỗi câu 4 pp; 5/6 loại câu có n ≤ 4 (conflict chỉ có n = 1), nên accuracy theo loại câu chỉ mang tính minh hoạ.
- Số lần chạy: chạy một lần, không lặp, và kết quả cache cố định. Model có nhiệt độ mặc định nên chạy lại không cache có thể đổi vài câu (ví dụ agentic q13).
- Giá token: lấy theo mặc định `PRICE_*` trong `config.py` (strong 2 / 10, fast 0.1 / 0.5 USD cho 1M token), là placeholder, không phải giá thật của Gemini. Tỉ lệ giữa các hệ thống vẫn đúng.
- Judge: cùng model với generator, chưa có judge độc lập.
- Cắt cụt: 1/150 câu trả lời (hybrid q19) vẫn bị cắt dù `max_tokens=4000`, do token thinking ẩn.
- Cấu hình tự chọ: các con số phụ thuộc vào các chỉnh sửa của tôi (graph_rag: lọc seed và điểm BM25 cho passage; ngân sách token). Số liệu Part 3 ở mục 3 được đo trước khi tăng `max_tokens`.

## 8. Khuyến nghị

> "Với một bộ tài liệu SDK thật của công ty, tôi sẽ chọn flat RAG (BM25 trên chunk theo heading) làm mặc định, kèm một vòng agentic nhẹ cho câu khó, và biên dịch wiki một lần như công cụ lint tài liệu chứ không như hệ thống trả lời vì trên 25 câu, flat đạt 92% với chi phí $0.0029/câu và không cần index, còn graph (82%), hybrid (90%) và agentic (90%) không hơn flat có ý nghĩa thống kê (mọi CI đều chứa 0)."

- Wiki và graph đắt hơn flat ở mỗi câu hỏi ($0.0047 và $0.0066 so với $0.0029), nên chi phí index ($0.35 / $0.68) không bao giờ hoà vốn về token.
- Wiki thua flat có ý nghĩa (−30 pp, CI [+10, +48]) vì bước nén làm mất chi tiết. Graph thuần còn tự từ chối nhầm (q14, q17).
- Giá trị riêng của wiki là phát hiện mâu thuẫn: nó là hệ thống duy nhất trả lời đúng q11, và tìm ra 4 mâu thuẫn thật trong tài liệu. Vì vậy tôi sẽ chạy `compile_wiki` định kỳ để sinh `_lint.md` cho người viết tài liệu, và chỉ chuyển sang wiki khi câu hỏi có dạng "tài liệu có nói khác nhau không".
- Agentic đáng giữ cho câu aggregation (q07: 1.0 so với 0.5 của flat) vì lại rẻ hơn flat ($0.0024/câu). Cần judge chặt hơn để tránh từ chối nhầm như q13.
- Với corpus lớn hơn hoặc câu hỏi nhiều bước hơn, nên chạy lại benchmark trên tập câu hỏi lớn hơn 25 trước khi đầu tư vào graph.
