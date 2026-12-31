import { Component, Input, output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { entrySummary, preset, Profile, ProctoringPolicy, recordingSummary, requirements } from '../../../services/proctoring';

interface Rules {
  proctoring: ProctoringPolicy;
  estimateGaze: boolean;
  flagHeadMovement: boolean;
  allowSpeech: boolean;
  disconnectPolicy: string;
}

@Component({
  selector: 'app-proctoring-settings',
  imports: [FormsModule],
  templateUrl: './proctoring-settings.html',
  styleUrl: './proctoring-settings.css',
})
export class ProctoringSettings {
  @Input({required: true}) rules!: Rules;
  readonly profiles: {name: Profile; description: string}[] = [
    { name: 'Light', description: 'Account and answers. No camera or mic.' },
    { name: 'Standard', description: 'One camera. No mic or profile photo.' },
    { name: 'Verified', description: 'Face check, camera, mic and screen.' },
  ];
  readonly checkPhotos = output<void>();
  readonly needs = requirements;
  readonly entry = entrySummary;
  readonly records = recordingSummary;
  get plan() { return this.rules.proctoring; }
  get custom() {
    const base = preset(this.plan.profile);
    return (Object.keys(base) as (keyof ProctoringPolicy)[]).some(k => base[k] !== this.plan[k])
      || this.rules.estimateGaze || this.rules.flagHeadMovement !== (base.profile === 'Verified');
  }
  choose(name: Profile) {
    this.rules.proctoring = preset(name);
    this.rules.flagHeadMovement = name === 'Verified';
    this.rules.estimateGaze = false;
    this.rules.allowSpeech = false;
    this.sync();
  }
  // Turning off a device can remove dependent checks, never switch on another device.
  sync() {
    const p = this.plan;
    if (p.faceCamera === 'Off') {
      p.microphone = p.deskCamera = 'Off';
      p.checkIn = 'AccountOnly';
    }
    if (p.faceCamera !== 'RecordAndAnalyze') this.rules.estimateGaze = this.rules.flagHeadMovement = false;
    if (p.checkIn !== 'VerifiedProfile') p.manualFallback = false;
    if (p.checkIn !== 'VerifiedProfile' || p.faceCamera !== 'RecordAndAnalyze') p.identity = 'Off';
    if (p.checkIn !== 'VerifiedProfile' || p.microphone === 'Off') p.verifySpeech = false;
    if (p.microphone === 'RecordAndFlagSpeech') this.rules.allowSpeech = false;
    if (!p.checkEnvironment) p.lockdown = false;
    if (this.logRequired) p.recordQuestionActivity = true;
    if (p.checkIn === 'VerifiedProfile') this.checkPhotos.emit();
  }
  get logRequired() {
    return this.rules.disconnectPolicy === 'Balanced' || this.rules.estimateGaze || this.plan.deskCamera !== 'Off';
  }
}
