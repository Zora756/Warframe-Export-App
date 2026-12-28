// The look of the app: light in the water, and its off switch. There are no pictures here.
// Nothing in this file is needed for an export, so a page still works if it is missing.
"use strict";
window.sea=(()=>{
let quiet=false;try{quiet=localStorage.getItem("still water")==="yes"}catch(e){}
const root=document.documentElement;root.classList.toggle("still",quiet);
const el=(tag,cls,...kids)=>{const e=document.createElement(tag);e.className=cls;e.append(...kids);return e};
const stencil=t=>el("span","st",t);
function light(){const sea=el("div","",el("i","ray"),el("i","ray"),el("i","ray"));sea.id="sea";sea.setAttribute("aria-hidden","true");document.body.prepend(sea)}
// The off switch. The system's reduced motion setting stops the light too, whatever this says.
function toggle(){
  const b=el("button","water","Moving light"),says=stencil("");b.type="button";
  const show=()=>{b.setAttribute("aria-pressed",!quiet);says.textContent="Decorative. Press to "+(quiet?"start":"stop")+" it"};
  b.onclick=()=>{quiet=!quiet;root.classList.toggle("still",quiet);try{localStorage.setItem("still water",quiet?"yes":"no")}catch(e){}show()};show();
  return el("div","waterbox",b,says)}
// The color and movement pages: a calm panel with a stencil under the title. Nothing moves there.
function workshop(caption){const h=document.getElementById("title");if(!h)return;
  root.classList.add("workshop");const head=el("div","masthead");h.before(head);head.append(h,stencil(caption))}
return{light,toggle,workshop}})();
