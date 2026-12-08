import ts from 'typescript'
import fs from 'node:fs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

function compile(path) {
  const source = fs.readFileSync(
    new URL(path, import.meta.url), 'utf8'
  )
  return ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.ESNext,
      target: ts.ScriptTarget.ES2022,
    },
  }).outputText
}

function moduleUrl(source) {
  return 'data:text/javascript;base64,' +
    Buffer.from(source).toString('base64')
}

const mapUrl = moduleUrl(
  compile('../src/lib/shelter-map.ts')
)

const facilitySource = compile(
  '../src/lib/shelter-facility.ts'
).replace(/['"]\.\/shelter-map['"]/g, JSON.stringify(mapUrl))

const { groupShelterFacilities: group } =
  await import(moduleUrl(facilitySource))

const { searchShelters } = await import(
  moduleUrl(compile('../src/lib/shelter-search.ts'))
)

const row = (regNo, animalCount, extra = {}) => ({
  regNo,
  animalCount,
  name: '\ub3d9\ubd80\ub3d9\ubb3c\ubcf4\ud638\ud611\ud68c',
  addr: 'Test address 46',
  tel: '051-701-7599',
  sido: 'Busan',
  sigungu: 'Haeundae',
  lat: 35.194817,
  lng: 129.20631,
  coordinateStatus: 'range_valid',
  weekdayOpenTime: '09:00',
  ...extra,
})

const recovered = [
  row('1', 69),
  row('2', 61, { lat: 35.19481 }),
  row('3', 56, {
    name: '(\uc0ac)\ub3d9\ubd80\ub3d9\ubb3c\ubcf4\ud638\ud611\ud68c',
  }),
  row('4', 98, {
    name: '\uc0ac\ub2e8\ubc95\uc778 \ub3d9\ubd80',
    lat: 35.19481,
  }),
]

test('merge four registrations and 284 animals', () => {
  const result = group(recovered)
  assert.equal(result.length, 1)
  assert.equal(result[0].animalCount, 284)
  assert.deepEqual(result[0].regNos, ['1','2','3','4'])
})

test('blocked coordinate remains separate', () => {
  const result = group([
    ...recovered,
    row('5', 54, {
      coordinateStatus: 'coordinate_conflict',
      lat: null,
      lng: null,
    }),
  ])
  assert.equal(result.length, 2)
  assert.equal(result.find(x => x.regNo === '5').lat, null)
  assert.equal(result.reduce((n,x) => n+x.animalCount,0),338)
})

test('different phone remains separate', () => {
  assert.equal(group([
    row('1', 10),
    row('2', 20, { tel: '051-999-9999' }),
  ]).length, 2)
})

test('different address remains separate', () => {
  assert.equal(group([
    row('1', 10),
    row('2', 20, { addr: 'Other address' }),
  ]).length, 2)
})

test('different facility name remains separate', () => {
  assert.equal(group([
    row('1', 10),
    row('2', 20, { name: 'Other facility' }),
  ]).length, 2)
})

test('coordinate distance over 100m prevents merge', () => {
  assert.equal(group([
    row('1', 10),
    row('2', 20, { lat: 35.197 }),
  ]).length, 2)
})

test('missing coordinates remain separate', () => {
  assert.equal(group([
    row('1', 10),
    row('2', 20, {
      lat: null,
      lng: null,
      coordinateStatus: 'missing',
    }),
  ]).length, 2)
})

test('duplicate registration is not counted twice', () => {
  assert.equal(group([
    row('1', 10),
    row('1', 10),
  ])[0].animalCount, 10)
})

test('merged operating hours are not fabricated', () => {
  assert.equal(group(recovered)[0].weekdayOpenTime, null)
})

test('original input is preserved', () => {
  const before = JSON.stringify(recovered)
  group(recovered)
  assert.equal(JSON.stringify(recovered), before)
})

test('multiple registration filter', () => {
  assert.equal(group(recovered)[0].regNos.join(','), '1,2,3,4')
})

test('facility aliases remain searchable', () => {
  const result = group(recovered)
  assert.equal(
    searchShelters(result, '\uc0ac\ub2e8\ubc95\uc778 \ub3d9\ubd80').length,
    1
  )
})
