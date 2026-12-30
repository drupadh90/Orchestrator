import { expect, test } from 'vitest'
import { officeQuality, placeLabel } from './office'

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

test('automatic office quality accounts for processor, memory and software rendering',()=>{
  expect(officeQuality('Auto',8,4)).toBe(0)
  expect(officeQuality('Auto',4,8)).toBe(0)
  expect(officeQuality('Auto',8,8,true)).toBe(0)
  expect(officeQuality('Auto',8,8)).toBe(1)
  expect(officeQuality('Performance',4,4)).toBe(2)
})
