export interface Observation {
  id:string; metric:string; geography:string; period:string; value:number; unit:string; kind:string; page:number|null; raw:string; sampleCount:number|null;
  report:{id:string; source:string; url:string; issue:string|null; publishedAt:string|null; collectedAt:string};
}
export interface Lane extends Observation {mom:number|null; yoy:number|null; prior:Observation|null; year:Observation|null}
export interface Dashboard {
  period:string|null; periods:string[]; lanes:Lane[]; observations:Observation[]; diesel:Observation[];
  statuses:{source:string;checkedAt:string;ok:boolean;message:string}[];
  conflicts:{metric:string;geography:string;period:string;selected:Observation;alternative:Observation}[];
  methodology:Record<string,string>;
}
