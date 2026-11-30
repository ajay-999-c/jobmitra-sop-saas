// Candidate-only layout; immutable references and the other workspaces are untouched.
export function candidateDeskMarkup(html){
 const navStart=html.indexOf('<div aria-label="Candidate Desk sections"'),start=html.indexOf('<div id="searchView">'),end=html.indexOf('<section class="hidden" id="poolView">',start);
 if(navStart<0||start<0||end<0)throw Error('Candidate navigation/search boundary missing');
 const block=html.slice(start,end).trim();
 const directory=block.slice('<div id="searchView">'.length,block.lastIndexOf('</div>'));
 const navigation='<div aria-label="Candidate Desk sections" class="tabs" role="tablist">'+[['dashboard','Candidate Dashboard'],['candidates','Candidates'],['paste','Candidate Paste'],['pool','JD Pools'],['resumes','Resumes']].map(([key,label])=>`<button class="tab" data-tab="${key}" role="tab" type="button">${label}</button>`).join('')+'</div>\n';
 html=html.slice(0,navStart)+navigation+html.slice(end);
 const a=html.indexOf('<section class="hidden" id="candidatesView">'),b=html.indexOf('<section class="hidden" id="resumesView">',a);
 if(a<0||b<0)throw Error('Candidate directory/profile boundary missing');
 html=html.slice(0,a)+`<section class="hidden" id="candidatesView"><div class="sectionHead" hidden></div><div id="candidateTable">${directory}</div><div aria-live="polite" class="candidate-profile-screen hidden" id="candidateProfileScreen"></div></section>\n`+html.slice(b);
 return html.replace('Skills, job title or keywords','Search candidates').replace('placeholder="e.g. Tally, GST, Python, FastAPI"','placeholder="Name, mobile, email, skills or job title"').replace('aria-label="Candidate search results"','aria-label="Candidates directory"').replace('<option value="relevance">','<option value="registered" selected>Newest registered</option><option value="relevance">');
}
