# blog-src — 글 원본

`blog/`는 이 폴더를 빌드한 결과입니다. **글은 여기서 고치고 빌드해서 배포합니다.**

```bash
python3 tools/build_blog.py          # blog/ · sitemap.xml · robots.txt 갱신 + 검사
python3 tools/verify_blog.py         # 배포 후 실제 브라우저 검증 + screenshots/
git add -A && git commit -m "post: 제목" && git push origin main
```

## 글 한 편의 최소 형태

```markdown
---
title: "제목"
slug: url-slug-2026
date: 2026-12-12
updated: 2026-12-12
category: 여행
tags: 태그1, 태그2
description: "검색 결과에 나갈 1~2문장 요약."
sources:
  - 출처 이름 (확인일) | https://example.com
---

## 소제목
본문
```

## 다른 문법

- 표: 일반 마크다운 표 (숫자 열 자동 오른쪽 정렬, 모바일 가로 스크롤 + 첫 열 고정)
- 차트: ```` ```chart ... ```` 블록 — `라벨 | 값 | accent` 줄, 선택 `title:` `unit:` `max:` `note:`
- 계산기 배너: front matter `cta_title`·`cta_text`·`cta_href`·`cta_label`
- 광고 자리: 본문에 `<!-- ad -->`, 중간 배너 `<!-- cta -->`

## 규칙

1. 개인정보(이름·전화·주소·계좌·주민번호) 금지 — 빌드 검사가 잡습니다.
2. 모든 숫자에 출처와 확인일. 추정치는 "추정"이라고 표시.
3. 요금이 바뀌면 새 글 대신 같은 글을 고치고 `updated`를 갱신.
4. 제휴 링크를 넣으면 바로 아래에 제휴 고지 한 줄.

전체 가이드: `work/blog-guide.md` (워크스페이스 기준)
