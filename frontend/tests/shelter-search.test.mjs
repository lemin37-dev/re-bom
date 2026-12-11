import ts from 'typescript'
import fs from 'node:fs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

const source = fs.readFileSync(
  new URL('../src/lib/shelter-search.ts', import.meta.url),
  'utf8'
)

const { outputText } = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
})

const { searchShelters } = await import(
  'data:text/javascript;base64,' +
  Buffer.from(outputText).toString('base64')
)

const shelters = [
  { regNo: '1', name: '구로댕냥이네', addr: '서울특별시 구로구', sido: '서울특별시', sigungu: '구로구' },
  { regNo: '2', name: '대구시수의사회(삼성)', addr: '대구광역시 서구 서대구로 24', sido: '대구광역시', sigungu: '서구' },
  { regNo: '3', name: '수원 보호센터', addr: '경기도 수원시', sido: '경기도', sigungu: '수원시' },
  { regNo: '4', name: '제주 보호센터', addr: '제주특별자치도 제주시', sido: '제주특별자치도', sigungu: '제주시' },
  { regNo: '5', name: '춘천 보호센터', addr: '강원특별자치도 춘천시', sido: '강원특별자치도', sigungu: '춘천시' },
  { regNo: '6', name: '경기 광주 보호센터', addr: '경기도 광주시', sido: '경기도', sigungu: '광주시' },
  { regNo: '7', name: '광주동물보호센터', addr: '광주광역시 북구', sido: '전남광주통합특별시', sigungu: '북구' },
]

const cases = [
  ['구로', ['1']],
  ['구로구', ['1']],
  ['서울 구로', ['1']],
  ['서울시 구로', ['1']],
  ['서울특별시 구로구', ['1']],
  ['구로댕냥이네', ['1']],
  ['서대구로', ['2']],
  ['대구 서구', ['2']],
  ['대구시 서구', ['2']],
  ['경기 수원', ['3']],
  ['경기도 수원시', ['3']],
  ['제주도', ['4']],
  ['강원도 춘천', ['5']],
  ['광주시', ['6']],
  ['광주', ['6']],
  ['경기도 광주시', ['6']],
  ['광주광역시', ['7']],
  ['전남광주통합특별시', ['7']],
  ['존재하지않는보호소', []],
  ['', ['1', '2', '3', '4', '5', '6', '7']],
]

for (const [keyword, expected] of cases) {
  test(keyword || 'EMPTY', () => {
    assert.deepEqual(
      searchShelters(shelters, keyword).map(s => s.regNo),
      expected
    )
  })
}
