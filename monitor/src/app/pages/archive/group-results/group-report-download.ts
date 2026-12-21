import { Component, Input, ChangeDetectorRef, OnChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../../../environments/environment';
interface GroupReport {group:string;exam:string;students:{name:string;status:string;grade:number|null;categories:{category:string;earned:number;maximum:number}[]}[];}
@Component({selector:'app-group-report-download',standalone:true,imports:[CommonModule],templateUrl: './group-report-download.html',
  styleUrl: './group-report-download.css'
})
export class GroupReportDownloadComponent implements OnChanges {
  @Input() group=''; @Input() examId=0;
  busy=false;error='';preview:GroupReport|null=null;private epoch=0;
  constructor(private http:HttpClient, private cdr:ChangeDetectorRef){}
  ngOnChanges(){this.epoch++;this.preview=null;this.error='';this.busy=false;}
  get approved(){return this.preview?.students.filter(s=>s.grade!==null).length||0;}
  get average() {
    const grades = this.preview?.students.flatMap(s => s.grade == null ? [] : [s.grade]) ?? [];
    return grades.length ? grades.reduce((total, value) => total + value, 0) / grades.length : null;
  }
  prepare(){
    if(this.busy||!this.examId)return;this.busy=true;this.error='';const epoch=this.epoch;
    this.http.get<GroupReport>(`${environment.apiUrl}/group-results`,{params:{group:this.group,examId:this.examId}}).subscribe({next:p=>{if(epoch!==this.epoch)return;this.preview=p;this.busy=false;this.cdr.markForCheck();},error:e=>{if(epoch!==this.epoch)return;this.error=e.error?.message||'Could not retrieve results.';this.busy=false;this.cdr.markForCheck();}});
  }
  download(){
    if(this.busy||!this.approved)return;this.busy=true;this.error='';const epoch=this.epoch;const examId=this.examId;
    this.http.get(`${environment.apiUrl}/group-results`,{params:{group:this.group,examId,format:'pdf'},responseType:'blob'}).subscribe({next:blob=>{
      if(epoch!==this.epoch)return;const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=`group-results-${examId}.pdf`;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);this.busy=false;this.cdr.markForCheck();
    },error:async e=>{if(epoch!==this.epoch)return;let message='Could not generate PDF. Try again.';try{message=JSON.parse(await e.error.text()).message||message;}catch{}if(epoch!==this.epoch)return;this.error=message;this.busy=false;this.cdr.markForCheck();}});
  }
}
