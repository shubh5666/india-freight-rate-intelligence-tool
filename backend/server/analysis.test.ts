import test from 'node:test';
import assert from 'node:assert/strict';
import {change,previousMonth,resolveVintages,summarize,type Observation} from './analysis.js';

function observation(overrides:Partial<Observation>={}):Observation{
  return {id:'a',metric:'freight',geography:'Delhi-Mumbai-Delhi',period:'2026-11',value:179000,unit:'INR round trip',kind:'reported',page:2,raw:'source row',sampleCount:null,
    report:{id:'r',source:'Shriram Finance',url:'https://example.test/report.pdf',issue:'2026-12',collectedAt:new Date('2026-12-24T00:00:00Z'),publishedAt:null},...overrides};
}

test('percentage changes require both periods and a nonzero denominator',()=>{
  assert.ok(Math.abs(change(110,100)!-10)<1e-10);
  assert.ok(Math.abs(change(90,100)!+10)<1e-10);
  assert.equal(change(100,0),null);
  assert.equal(change(undefined,100),null);
});

test('previous month handles the January year boundary',()=>{
  assert.equal(previousMonth('2026-01'),'2025-12');
  assert.equal(previousMonth('2026-11'),'2026-10');
});

test('newer bulletin wins while conflicting reported value remains listed',()=>{
  const newer=observation({id:'new',value:179000,report:{id:'new-report',source:'Shriram Finance',url:'https://example.test/new.pdf',issue:'2026-12',collectedAt:new Date('2026-12-24Z'),publishedAt:null}});
  const older=observation({id:'old',value:177000,report:{id:'old-report',source:'Shriram Finance',url:'https://example.test/old.pdf',issue:'2026-11',collectedAt:new Date('2026-11-24Z'),publishedAt:null}});
  const result=resolveVintages([older,newer]);
  assert.equal(result.observations[0].value,179000);
  assert.equal(result.conflicts.length,1);
  assert.equal(result.conflicts[0].alternative.value,177000);
});

test('lane summary uses same-lane adjacent period and leaves missing comparisons unavailable',()=>{
  const current=observation();
  const previous=observation({id:'p',period:'2026-10',value:177000});
  const year=observation({id:'y',period:'2025-11',value:166000});
  const [row]=summarize([current,previous,year],'2026-11','','all');
  assert.ok(Math.abs(row.mom!-(179000/177000-1)*100)<1e-10);
  assert.ok(Math.abs(row.yoy!-(179000/166000-1)*100)<1e-10);
  const [withoutHistory]=summarize([current],'2026-11','','all');
  assert.equal(withoutHistory.mom,null);
  assert.equal(withoutHistory.yoy,null);
});
