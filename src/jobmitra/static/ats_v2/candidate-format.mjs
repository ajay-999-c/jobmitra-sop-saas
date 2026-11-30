// Presentation only: canonical months/years and search values are never rounded here.
const yearsFormat=new Intl.NumberFormat('en-IN',{maximumFractionDigits:2,useGrouping:false});
export function formatExperienceYears(value,missing='Not recorded'){
 if(value===null||value===undefined||value==='')return missing;
 const n=Number(value);return Number.isFinite(n)&&n>=0?yearsFormat.format(n)+' yr':missing;
}
