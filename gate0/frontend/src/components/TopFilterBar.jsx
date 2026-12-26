import React, { useState } from 'react';
import { Search, Filter, RotateCcw, X } from 'lucide-react';
import { CALL_STATE_LIST } from '../utils/constants';

const dateKey=(offset=0)=>{const d=new Date();d.setDate(d.getDate()+offset);return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');};
const groups=['Completed','Callback Scheduled','Callback Requested','Callback Missed','Callback Done','Unanswered','Retrying','Failed','Not Confirmed','Declined','Needs Attention','Skipped','In Call','In Queue'];
export const TopFilterBar=({searchQuery,setSearchQuery,dateFilter,setDateFilter,customDate,setCustomDate,districtFilter,setDistrictFilter,languageFilter,setLanguageFilter,statusFilter,setStatusFilter,totalCount,filteredCount,resetFilters,availableDistricts=[],availableLanguages=[]})=>{
  const [advanced,setAdvanced]=useState(false);
  const filtered=Boolean(searchQuery || dateFilter!=='today' || districtFilter!=='all' || languageFilter!=='all' || statusFilter!=='all');
  const preset=id=>{setDateFilter(id);setCustomDate(id==='today'?dateKey():id==='yesterday'?dateKey(-1):'');};
  return <section className="dashboard-card dashboard-call-filters">
    <div className="dashboard-card-heading"><div><h2>All calls <small>{filteredCount} of {totalCount} calls</small></h2></div>{filtered&&<button className="dashboard-text-button" onClick={resetFilters}><RotateCcw size={14}/> Reset</button>}</div>
    <div className="dashboard-filter-line">
      <label className="dashboard-search"><Search size={16}/><input aria-label="Search call logs" placeholder="Search farmer, phone or call ID" value={searchQuery} onChange={e=>setSearchQuery(e.target.value)}/>{searchQuery&&<button aria-label="Clear search" onClick={()=>setSearchQuery('')}><X size={15}/></button>}</label>
      <select aria-label="Filter by status or call state" value={statusFilter} onChange={e=>setStatusFilter(e.target.value)}><option value="all">All statuses</option><optgroup label="Call states (S01–S14)">{CALL_STATE_LIST.map(st=><option key={st.id} value={st.id}>{st.id} — {st.label}</option>)}</optgroup><optgroup label="Follow-up and exception groups">{groups.map(s=><option key={s} value={s}>{s}</option>)}</optgroup></select>
      <button className="dashboard-control" aria-expanded={advanced} onClick={()=>setAdvanced(!advanced)}><Filter size={15}/> Filters</button>
    </div>
    {advanced&&<div className="dashboard-filter-advanced">
      <div className="dashboard-segments">{[['today','Today'],['yesterday','Yesterday'],['twoDays','Last 2 days'],['all','All dates']].map(([id,label])=><button key={id} aria-pressed={dateFilter===id} onClick={()=>preset(id)}>{label}</button>)}</div>
      <label>Date <input type="date" value={customDate||''} onChange={e=>{setCustomDate(e.target.value);setDateFilter(e.target.value?'custom':'all');}}/></label>
      <label>District <select value={districtFilter} onChange={e=>setDistrictFilter(e.target.value)}><option value="all">All districts</option>{availableDistricts.map(d=><option key={d}>{d}</option>)}</select></label>
      <label>Language <select value={languageFilter} onChange={e=>setLanguageFilter(e.target.value)}><option value="all">All languages</option>{availableLanguages.map(l=><option key={l}>{l}</option>)}</select></label>
    </div>}
  </section>;
};
