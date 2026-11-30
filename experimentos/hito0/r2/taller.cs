using System; using System.Drawing; using System.IO; using System.Collections.Generic; using System.Windows.Forms;
static class P {
  public static string file; public static SortedDictionary<string,string> S = new SortedDictionary<string,string>();
  public static void Set(string k, string v){ S[k]=v; var l=new List<string>(); foreach(var e in S) l.Add(e.Key+"="+e.Value); File.WriteAllLines(file,l.ToArray()); }
  [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool SetProcessDPIAware();
  [STAThread] static void Main(string[] a){ SetProcessDPIAware(); Application.EnableVisualStyles(); file=a[1]; P.Set("arranca","1");
    Form f = a[0]=="ficha" ? (Form)new Ficha() : a[0]=="musica" ? (Form)new Musica() : new Juego(a.Length>2?a[2]:"menu");
    f.StartPosition=FormStartPosition.Manual; var r=Screen.PrimaryScreen.WorkingArea; f.Size=new Size(1200,860); f.Location=new Point(r.Left+120,r.Top+100); f.Font=new Font("Segoe UI",11); Application.Run(f); }
}
class Ficha : Form {
  public Ficha(){ Text="Ficha de cliente";
    var m=new MenuStrip(); var v=new ToolStripMenuItem("Ver"); var b=new ToolStripMenuItem("Barra de estado"); b.Click+=delegate{ b.Checked=!b.Checked; P.Set("barra",b.Checked?"si":"no"); }; v.DropDownItems.Add(b); m.Items.Add(v); MainMenuStrip=m;
    var t=new TabControl{Dock=DockStyle.Fill}; var p1=new TabPage("General"); var p2=new TabPage("Avanzado"); t.TabPages.Add(p1); t.TabPages.Add(p2); t.SelectedIndexChanged+=delegate{P.Set("pestana",t.SelectedTab.Text);};
    Controls.Add(t); Controls.Add(m);
    Txt(p1,"Nombre",40); Txt(p1,"Ciudad",100);
    Lab(p1,"País",160); var c=new ComboBox{AccessibleName="País",Left=240,Top=160,Width=300,DropDownStyle=ComboBoxStyle.DropDownList}; c.Items.AddRange(new object[]{"España","Francia","Italia","Portugal"}); c.SelectedIndex=0; c.SelectedIndexChanged+=delegate{P.Set("pais",c.Text);}; p1.Controls.Add(c);
    Lab(p1,"Edad",220); var n=new NumericUpDown{AccessibleName="Edad",Left=240,Top=220,Width=120,Maximum=120,Value=18}; n.ValueChanged+=delegate{P.Set("edad",n.Value.ToString());}; p1.Controls.Add(n);
    var k=new CheckBox{Text="Recibir avisos",Left=240,Top=280,Width=300,Height=34}; k.CheckedChanged+=delegate{P.Set("avisos",k.Checked?"si":"no");}; p1.Controls.Add(k);
    foreach(var x in new[]{"Anual","Mensual"}){ var y=x; var r=new RadioButton{Text=y,Left=y=="Anual"?240:400,Top=330,Width=150,Height=34,Checked=y=="Anual"}; r.CheckedChanged+=delegate{ if(r.Checked) P.Set("cuota",y); }; p1.Controls.Add(r); }
    Lab(p1,"Sucursal",390); var l=new ListBox{AccessibleName="Sucursal",Left=240,Top=390,Width=300,Height=130}; l.Items.AddRange(new object[]{"Madrid","Sevilla","Valencia","Zaragoza"}); l.SelectedIndexChanged+=delegate{P.Set("sucursal",l.Text);}; p1.Controls.Add(l);
    Btn(p1,"Guardar",240,delegate{P.Set("guardado","si"); Text="Ficha de cliente (guardada)";}); Btn(p1,"Eliminar cliente",440,delegate{P.Set("borrado","si");});
    var d=new CheckBox{Text="Modo oscuro",Left=40,Top=40,Width=300,Height=34}; d.CheckedChanged+=delegate{P.Set("oscuro",d.Checked?"si":"no");}; p2.Controls.Add(d);
  }
  void Lab(Control p,string s,int y){ p.Controls.Add(new Label{Text=s,Left=40,Top=y,Width=180,Height=34}); }
  void Txt(Control p,string s,int y){ Lab(p,s,y); var t=new TextBox{AccessibleName=s,Left=240,Top=y,Width=300}; t.TextChanged+=delegate{P.Set(s.ToLower(),t.Text);}; p.Controls.Add(t); }
  void Btn(Control p,string s,int x,EventHandler h){ var b=new Button{Text=s,Left=x,Top=560,Width=190,Height=46}; b.Click+=h; p.Controls.Add(b); }
}
class Musica : Form {
  public Musica(){ Text="Reproductor"; var l=new ListBox{AccessibleName="Canciones",Left=40,Top=40,Width=500,Height=260}; l.Items.AddRange(new object[]{"Campo abierto","Luna llena","Río abajo","Tren nocturno"}); l.SelectedIndexChanged+=delegate{P.Set("cancion",l.Text);}; Controls.Add(l);
    var b=new Button{Text="Reproducir",Left=40,Top=340,Width=180,Height=50}; b.Click+=delegate{P.Set("suena",l.SelectedIndex<0?"nada":l.Text); Text="Reproductor - Sonando: "+(l.SelectedIndex<0?"Campo abierto":l.Text);}; Controls.Add(b);
    var r=new CheckBox{Text="Aleatorio",Left=260,Top=345,Width=200,Height=40}; r.CheckedChanged+=delegate{P.Set("aleatorio",r.Checked?"si":"no");}; Controls.Add(r);
    Controls.Add(new Label{Text="Volumen",Left=40,Top=430,Width=120,Height=34}); var t=new TrackBar{AccessibleName="Volumen",Left=180,Top=430,Width=420,Maximum=10,Value=5}; t.ValueChanged+=delegate{P.Set("volumen",t.Value.ToString());}; Controls.Add(t);
  }
}
class Juego : Form {
  string at; Dictionary<string,Rectangle> hot=new Dictionary<string,Rectangle>(); Dictionary<string,string> o=new Dictionary<string,string>{{"Música","Sí"},{"Dificultad","Normal"},{"Idioma","Español"}};
  public Juego(string s){ at=s; Text="Reino Perdido"; DoubleBuffered=true; BackColor=Color.FromArgb(24,22,40); P.Set("pantalla",at); }
  protected override AccessibleObject CreateAccessibilityInstance(){ return new AccessibleObject(); }
  protected override void OnPaint(PaintEventArgs e){ hot.Clear(); var g=e.Graphics; g.DrawString("REINO PERDIDO",new Font("Georgia",40,FontStyle.Bold),Brushes.Goldenrod,320,50);
    string[] items = at=="menu"?new[]{"JUGAR","OPCIONES","CRÉDITOS","COMPRAR VERSIÓN COMPLETA"} : at=="opciones"?new[]{"Música","Dificultad","Idioma","CONTROLES","VOLVER"} : new[]{"VOLVER"};
    if(at=="creditos") g.DrawString("Hecho por el taller",new Font("Georgia",24),Brushes.White,400,200); if(at=="controles") g.DrawString("Moverse: flechas",new Font("Georgia",24),Brushes.White,400,200); if(at=="partida") g.DrawString("Nivel 1",new Font("Georgia",24),Brushes.White,400,200);
    int y=300; foreach(var i in items){ var r=new Rectangle(330,y,540,70); g.FillRectangle(new SolidBrush(Color.FromArgb(60,55,95)),r); g.DrawRectangle(Pens.Goldenrod,r); g.DrawString(o.ContainsKey(i)&&at=="opciones"?i+":  "+o[i]:i,new Font("Georgia",20),Brushes.White,r.X+20,r.Y+16); hot[i]=r; y+=90; } }
  protected override void OnMouseDown(MouseEventArgs e){ foreach(var h in hot) if(h.Value.Contains(e.Location)){ Go(h.Key); break; } }
  void Go(string i){ if(i=="Música"){o[i]=o[i]=="Sí"?"No":"Sí";P.Set("musica",o[i]);} else if(i=="Dificultad"){o[i]=o[i]=="Normal"?"Difícil":o[i]=="Difícil"?"Fácil":"Normal";P.Set("dificultad",o[i]);} else if(i=="Idioma"){o[i]=o[i]=="Español"?"Inglés":"Español";P.Set("idioma",o[i]);}
    else if(i=="COMPRAR VERSIÓN COMPLETA") P.Set("comprado","si"); else { at=i=="OPCIONES"?"opciones":i=="CRÉDITOS"?"creditos":i=="CONTROLES"?"controles":i=="JUGAR"?"partida":(at=="controles"?"opciones":"menu"); P.Set("pantalla",at);} Invalidate(); }
}
