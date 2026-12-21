import { ChangeDetectorRef, inject, Component, ElementRef, ViewChild, signal } from '@angular/core';

interface Choice {
  title: string;
  message: string;
  action: string;
  destructive?: boolean;
  reason?: boolean;
}

@Component({
  selector: 'app-confirmation',
  template: `
    <dialog #panel aria-labelledby="choice-heading" aria-describedby="choice-description"
            (cancel)="dismiss()">
      @if (choice(); as item) {
        <h3 id="choice-heading">{{ item.title }}</h3>
        <p id="choice-description">{{ item.message }}</p>
        @if (item.reason) {
          <label>Reason for the record
            <textarea rows="4" maxlength="2000" [value]="notes()" (input)="notes.set($any($event.target).value)"></textarea>
          </label>
        }
        <footer>
          <button type="button" class="secondary" (click)="dismiss()">Cancel</button>
          <button type="button" [class]="item.destructive ? 'stop-attempt' : 'action'"
                  [disabled]="item.reason && !notes().trim()" (click)="accept()">{{ item.action }}</button>
        </footer>
      }
    </dialog>`,
  styles: [`
    dialog { width: min(440px, 94vw); padding: 24px; border: 1px solid var(--line); border-radius: 16px;
      background: white; color: var(--ink); box-shadow: 0 20px 70px #102b4326; overflow-wrap: anywhere; }
    dialog::backdrop { background: #102b4366; }
    h3 { font-size: 20px; }
    p { margin: 10px 0 18px; color: var(--muted); }
    textarea { display: block; width: 100%; padding: 10px; border: 1px solid var(--line); border-radius: 8px; margin: 6px 0 16px; }
    footer { display: flex; justify-content: end; flex-wrap: wrap; gap: 10px; }
    .stop-attempt { min-height: 42px; margin: 0; }
  `]
})
export class Confirmation {
  @ViewChild('panel') panel!: ElementRef<HTMLDialogElement>;
  private readonly cdr = inject(ChangeDetectorRef);
  readonly choice = signal<Choice | null>(null);
  readonly notes = signal('');
  private proceed?: (reason: string) => void;

  ask(choice: Choice, proceed: (reason: string) => void) {
    this.choice.set(choice);
    this.notes.set('');
    this.proceed = proceed;
    this.cdr.detectChanges();
    this.panel.nativeElement.showModal();
  }

  dismiss() {
    this.proceed = undefined;
    this.panel.nativeElement.close();
    this.choice.set(null);
  }

  accept() {
    const action = this.proceed;
    const notes = this.notes().trim();
    if (this.choice()?.reason && !notes) return;
    this.dismiss();
    action?.(notes);
  }
}
