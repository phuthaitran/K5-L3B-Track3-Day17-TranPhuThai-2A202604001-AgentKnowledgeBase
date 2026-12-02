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

Kết quả build: 110 trang → 614 facts, 22 trang wiki (+ `index.md`, `_lint.md`). Phát hiện 16 trang gần trùng, tất cả là `graph-nexus-timeline-react-*` → `graph-nexus-timeline-js-*`. Cặp `timeline-*-migration` không bị gộp vì nội dung thật sự khác nhau, nên q14 vẫn còn đủ 2 nguồn. Topic lớn nhất là `timeline-component` (44 trang), nhỏ nhất `troubleshooting`, `timeline-migration` (2 trang).

- Dòng `CONFLICT:` tìm được (trích nguyên văn) và kết quả kiểm tra trên trang gốc: `grep -l CONFLICT data/wiki/*.md` ra 3 trang (`dependencies-security`, `getting-started`, `rendering-performance`), tổng 6 dòng (5 mâu thuẫn khác nhau, mâu thuẫn chế độ render xuất hiện ở 2 topic).

| # | Dòng `CONFLICT:` (rút gọn từ `_lint.md`) | Kiểm tra trên trang gốc | Kết luận |
|---|---|---|---|
| 1 | "`[graph-nexus-about-security]` and `[graph-nexus-integrations-third-party-libraries]` state that using PDF chart export requires importing third-party plugins (PDFKit and optionally SVG-to-PDFKit) vs `[graph-nexus-features-pdf-export]` which states that PDF export has no external dependencies" | `features-pdf-export` mục Dependencies: "None. The PDF writer is built into Nexus, so there is nothing extra to install…"; `about-security`: "Using PDF chart export requires importing PDFKit and optionally SVG-to-PDFKit as third-party plugins"; `third-party-libraries`: "PDF export uses PDFKit and can also use SVG-to-PDFKit" | Mâu thuẫn thật (chính là q11) |
| 2 | "'auto' is recommended as the default rendering mode `[graph-nexus-about-performance]` vs WebGL is set as the default rendering method `[graph-nexus-basics-architecture]` / Nexus 3.5 and later use WebGL by default `[graph-nexus-integrations-webgl]`" | `about-performance`: "We recommend leaving Nexus in its default 'auto' mode"; `basics-architecture`: "WebGL (default)"; `integrations-webgl`: "Nexus 3.5 and later use WebGL by default" | Mâu thuẫn thật (mặc định là `auto` hay `WebGL`) |
| 3 | "`[graph-nexus-best-practices-obfuscation-requirements]` specifies that source code must be obscured … bundle size padded by at least 20% vs `[graph-nexus-timeline-js-obfuscation-requirements]` which states that Graph Nexus ships readable ES-module source and does not require obfuscation" | `best-practices-obfuscation-requirements`: "The final file containing Nexus is at least 20% larger…"; `timeline-js-obfuscation-requirements`: "Graph Nexus ships readable ES-module source and does not require obfuscation, bundle-size padding…" | Mâu thuẫn thật, nằm ở hai section khác nhau nên flat RAG khó thấy cùng lúc |
| 4 | "Graph Nexus has 'no runtime dependencies' … vs 'using map mode requires importing Leaflet as a third-party plugin' [graph-nexus-about-security, graph-nexus-installing-upgrading]. (Note: `site` states that Leaflet ships inside the package…)" | `basics-architecture` tự nói "The only features requiring third-party plugins are optional to use"; nhưng `about-security` ("requires importing Leaflet as a third-party plugin") vs `site` ("Leaflet … ships inside the package") | Một phần đúng: "không phụ thuộc runtime" vs "plugin tuỳ chọn" không mâu thuẫn; mâu thuẫn thật là Leaflet phải import hay có sẵn trong package |
| 5 | "`[graph-nexus-basics-architecture]` … state that Nexus does not define global variables … vs `[graph-nexus-installing-installing-graph-nexus]` which states that loading Graph Nexus via a script tag defines a global `GraphNexus` object" | `basics-architecture`: "Nexus doesn't … define global variables"; `installing-graph-nexus`: bản UMD "defines a global `GraphNexus`" | Dương tính giả / mâu thuẫn yếu: bản UMD cho script tag luôn cần một namespace toàn cục; đây là ngữ cảnh khác (ESM vs UMD) chứ không phải tài liệu sai |

Đánh giá: 3/5 mâu thuẫn là thật, 1 đúng một phần, 1 là dương tính giả. Mâu thuẫn quan trọng nhất cho benchmark (PDF, q11) được tìm ra. Hỏi thử `python -m kb.compile_wiki --ask "Does PDF export need a third-party library?"` thì wiki trả lời "The sources contradict each other on this point…" và trích đủ hai phía, trong khi flat (cả `fixed` và `heading`) và agentic ở mục 2–3 đều chỉ nêu phía PDFKit. Lợi thế này đến từ việc mâu thuẫn đã được "biên dịch sẵn" vào trang wiki `dependencies-security`, chứ không phải lúc hỏi mới phải phát hiện.

- Chi phí index wiki (`out/index_costs.json`): 122 lời gọi (100 fast ghi chú trang + 22 strong biên dịch topic), 173 853 token vào / 37 988 token ra, 582 giây LLM (tuần tự; chạy với 4 worker), ước tính $0.315 theo bảng giá trong `.env`/`config.PRICE`. Lưu ý: 10 trang đầu đã được ghi chú trong lần smoke test `--limit 10` (lưu ở `out/page_notes.json`) nên không bị tính lại; chi phí thật cao hơn thêm khoảng 10 lời gọi fast (không đáng kể, vì giá fast thấp hơn strong ~20 lần). Phần lớn chi phí là 22 lời gọi strong, vì mỗi lời gọi biên dịch đưa vào toàn bộ facts của topic.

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

Dán bảng chính từ `out/benchmark.md`:

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|

1. Hệ thống thắng ở từng loại câu, và vì sao (1–2 câu cụ thể làm dẫn chứng): …
2. Recall có giải thích được accuracy không? Trường hợp recall cao mà vẫn sai: …
3. Điểm hoà vốn của wiki / graph (cách tính và kết quả): …
4. Kiểm tra tay 5 câu: đồng ý với judge …/5. Thiên lệch có thể có khi judge cùng model với generator: …

Giới hạn của kết quả (cỡ mẫu, số lần chạy, giá token có thật hay placeholder): …

## 8. Khuyến nghị

> *"Với một bộ tài liệu SDK thật của công ty, tôi sẽ chọn … vì …"*

(3–5 câu, dựa trên số liệu ở mục 7.)
