import {rpc} from './_db.js';export default (q,s)=>rpc('snapshot',{},s,10);
