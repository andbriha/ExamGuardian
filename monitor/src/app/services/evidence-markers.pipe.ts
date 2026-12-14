import { Pipe, PipeTransform } from '@angular/core';
import { timelineMarkers } from './evidence-timeline';
import type { VideoChunkDto, ViolationAlertDto } from './violation.service';

@Pipe({ name: 'evidenceMarkers', standalone: true })
export class EvidenceMarkersPipe implements PipeTransform {
  transform(events: ViolationAlertDto[], chunks: VideoChunkDto[], index: number, duration: number) {
    const selected = chunks.find(chunk => chunk.chunkIndex === index);
    return timelineMarkers(events, selected, duration);
  }
}
