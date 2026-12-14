import { of, throwError, Subject } from 'rxjs';
import { ViolationDetailComponent } from './violation-detail';

describe('Manual review', () => {
  function setup() {
    const api = jasmine.createSpyObj('observations',['markAsReviewed','getEvidence','getById']);
    const location = jasmine.createSpyObj('location',['back','replaceState']);
    const cdr = jasmine.createSpyObj('changes',['detectChanges']);
    const component = new ViolationDetailComponent({} as never,location,api,{} as never,{} as never,cdr);
    component.currentViolation = {id:7,examSessionId:3,violationType:'looking_down',confidence:0.7,relativeTimestampSeconds:2,timestamp:'2026-10-14T12:00:00Z',isReviewed:false,reviewDecision:'Pending',reviewVersion:'v1',eventId:'test'};
    api.getEvidence.and.returnValue(of(new Blob()));
    api.getById.and.returnValue(of({reviewHistoryJson:'[]',reviewVersion:'v2'}));
    component.review.notes='Context checked';
    return {component,api,location};
  }
  it('waits for the new version before accepting another decision', () => {
    const {component, api} = setup();
    const fresh = new Subject<object>();
    api.markAsReviewed.and.returnValue(of(undefined));
    api.getById.and.returnValue(fresh);
    component.confirmViolation();
    component.rejectViolation();
    expect(api.markAsReviewed).toHaveBeenCalledTimes(1);
    fresh.next({reviewVersion: 'v2'});
    component.rejectViolation();
    expect(api.markAsReviewed).toHaveBeenCalledWith(7, 'Dismissed', 'Context checked', 'v2');
    component.ngOnDestroy();
  });

  it('keeps a saved decision if the follow-up read fails and retries only the read', () => {
    const {component, api} = setup();
    api.markAsReviewed.and.returnValue(of(undefined));
    api.getById.and.returnValues(throwError(() => new Error('offline')), of({reviewVersion: 'v2'}));
    component.confirmViolation();
    expect(component.review.success).toContain('#7');
    expect(component.review.error).toBeTruthy();
    expect(component.currentViolation?.reviewDecision).toBe('Confirmed');
    component.confirmViolation();
    component.reloadObservation();
    expect(api.markAsReviewed).toHaveBeenCalledTimes(1);
    expect(component.currentViolation?.reviewVersion).toBe('v2');
    expect(component.review.error).toBe('');
    component.ngOnDestroy();
  });

  it('preserves the draft and refreshes the timeline after a concurrent review', () => {
    const {component, api} = setup();
    component.sessionViolations = [{...component.currentViolation!}];
    api.markAsReviewed.and.returnValue(throwError(() => ({status: 409, error: {message: 'Conflict'}})));
    api.getById.and.returnValue(of({reviewVersion: 'v3', reviewNotes: 'Other reviewer'}));
    component.confirmViolation();
    component.confirmViolation();
    expect(api.markAsReviewed).toHaveBeenCalledTimes(1);
    expect(component.review.error).toBe('Conflict');
    component.reloadObservation();
    expect(component.review.notes).toBe('Context checked');
    expect(component.sessionViolations[0].reviewVersion).toBe('v3');
    component.ngOnDestroy();
  });

  it('persists distinct confirmation and dismissal with the reason', () => {
    const {component,api}=setup(); api.markAsReviewed.and.returnValue(of(undefined));
    component.confirmViolation(); expect(api.markAsReviewed).toHaveBeenCalledWith(7,'Confirmed','Context checked','v1');
    component.rejectViolation(); expect(api.markAsReviewed).toHaveBeenCalledWith(7,'Dismissed','Context checked','v2');
    component.noViolation(); expect(api.markAsReviewed).toHaveBeenCalledWith(7,'NoViolation','Context checked','v2');
    component.insufficientEvidence(); expect(api.markAsReviewed).toHaveBeenCalledWith(7,'InsufficientEvidence','Context checked','v2');
  });
  it('does not claim success or navigate away when the save failed', () => {
    const {component,api,location}=setup(); api.markAsReviewed.and.returnValue(throwError(() => new Error('offline')));
    component.confirmViolation(); expect(component.review.error).toContain('не збережено'); expect(location.back).not.toHaveBeenCalled();
  });
  it('requires a reason instead of confirming with one click', () => {
    const {component,api}=setup(); component.review.notes='  ';
    component.confirmViolation(); expect(api.markAsReviewed).not.toHaveBeenCalled();
    expect(component.review.error).toContain('Поясніть');
  });
  it('reviews the selected event even when its recording is missing and restores per-event drafts', () => {
    const {component,api}=setup(); api.markAsReviewed.and.returnValue(of(undefined));
    const first=component.currentViolation!;
    const second={...first,id:8,reviewNotes:'',eventId:'second'};
    component.seekToViolation(second);
    expect(component.currentViolation?.id).toBe(8);
    expect(component.review.notes).toBe('');
    component.review.notes='Second reason'; component.noViolation();
    expect(api.markAsReviewed).toHaveBeenCalledWith(8,'NoViolation','Second reason','v1');
    component.seekToViolation(first); expect(component.review.notes).toBe('Context checked');
    component.seekToViolation(second); expect(component.review.notes).toBe('Second reason');
  });
  it('does not switch the review target while saving and stays after success', () => {
    const {component,api,location}=setup(); const saved=new Subject<void>(); api.markAsReviewed.and.returnValue(saved);
    component.confirmViolation(); component.seekToViolation({...component.currentViolation!,id:8});
    expect(component.currentViolation?.id).toBe(7);
    saved.next(); expect(location.back).not.toHaveBeenCalled(); expect(component.review.success).toContain('#7');
  });
  it('ignores evidence arriving for a previous selection', () => {
    const {component,api}=setup(); const old=new Subject<Blob>(); api.getEvidence.and.returnValue(old);
    component.selectObservation({...component.currentViolation!,id:8});
    api.getEvidence.and.returnValue(of(new Blob()));
    component.selectObservation({...component.currentViolation!,id:9}); const image=component.evidenceImageUrl;
    expect(old.observed).toBeFalse();
    old.next(new Blob()); expect(component.evidenceImageUrl).toBe(image);
    component.ngOnDestroy();
  });

  it('advances only after saving and skips events waiting for evidence', () => {
    const {component,api}=setup(); api.markAsReviewed.and.returnValue(of(undefined));
    const first=component.currentViolation!;
    component.sessionViolations=[first,{...first,id:8,reviewDecision:'InsufficientEvidence'},{...first,id:9,reviewNotes:''}];
    component.review.decision='NoViolation'; component.saveSelected(true);
    expect(api.markAsReviewed).toHaveBeenCalledWith(7,'NoViolation','Context checked','v1');
    expect(component.currentViolation?.id).toBe(9); expect(component.review.notes).toBe('');
  });
  it('ignores an obsolete video source response after switching streams', () => {
    const {component,api}=setup(); const camera=new Subject<unknown>();
    api.getVideoChunks=jasmine.createSpy().and.returnValues(camera,of([{chunkIndex:1,url:'screen',metadata:{startOffsetSeconds:0,durationSeconds:60,stream:'screen'}}]));
    component.changeStream('camera'); component.changeStream('screen');
    expect(camera.observed).toBeFalse();
    camera.next([{chunkIndex:1,url:'old-camera',metadata:{startOffsetSeconds:0,durationSeconds:60}}]);
    expect(component.player.url).toBe('screen'); expect(component.player.stream).toBe('screen');
  });

});
