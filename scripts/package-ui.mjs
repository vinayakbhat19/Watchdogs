import {cpSync, existsSync, rmSync, copyFileSync} from 'node:fs'
import {fileURLToPath} from 'node:url'
import {dirname, join} from 'node:path'
const root=dirname(dirname(fileURLToPath(import.meta.url)))
const source=join(root,'dist'), target=join(root,'watchdog','ui')
if(!existsSync(join(source,'index.html'))) throw Error('Build the web UI first')
rmSync(target,{recursive:true,force:true})
cpSync(source,target,{recursive:true})
const notice=join(root,'THIRD_PARTY_NOTICES.txt')
if(existsSync(notice))copyFileSync(notice,join(target,'THIRD_PARTY_NOTICES.txt'))
