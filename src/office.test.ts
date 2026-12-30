import { expect, test } from 'vitest'
import { placeLabel } from './office'

test('workers at adjacent desks keep separate clickable labels',()=>{
  const tags:{id:string,x:number,y:number}[]=[]
  for(let i=0;i<12;i++)placeLabel(tags,String(i),600+i%3*38,315+12*(i%2),1000,700)
  expect(tags.length).toBe(12)
  for(const [index,t] of tags.entries()){
    expect(t.x*10).toBeGreaterThanOrEqual(82)
    expect(t.x*10).toBeLessThanOrEqual(918)
    for(const other of tags.slice(index+1)){
      expect(Math.abs(t.x-other.x)*10>=162 || Math.abs(t.y-other.y)*7>=42).toBe(true)
    }
  }
})
