import { Component, input, output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DraftQuestion, interactionError } from './question-types';

@Component({
  selector: 'app-answer-key',
  imports: [FormsModule],
  templateUrl: './answer-key.html',
  styleUrls: ['../../../../styles/fields.css', './answer-key.css']
})
export class AnswerKeyComponent {
  readonly question = input.required<DraftQuestion>();
  readonly index = input.required<number>();
  readonly addOption = output<void>();
  readonly removeOption = output<number>();
  readonly toggleOption = output<number>();
  readonly interactionError = interactionError;
}
