const esbuild=require('esbuild'),fs=require('fs'),path=require('path');
const result=esbuild.buildSync({entryPoints:[path.join(__dirname,'main.js')],bundle:true,format:'iife',platform:'browser',minify:true,write:false,legalComments:'inline'});
const lib=path.resolve(path.dirname(require.resolve('three')),'../LICENSE');
const html=fs.readFileSync(path.join(__dirname,'index.html'),'utf8').replace('/*BUNDLE*/',()=>'/*'+fs.readFileSync(lib,'utf8')+'*/\n'+result.outputFiles[0].text.replace(/<\/script/gi,'<\\/script'));
fs.writeFileSync(process.argv[2],html)
