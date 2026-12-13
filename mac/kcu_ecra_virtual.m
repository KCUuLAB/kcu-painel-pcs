// KCU Ecra virtual (08/12/2026): cria um ecra virtual (por defeito 1920x1080 a 60 Hz) e poe o ecra fisico (o aparelho
// do HDMI, que so aceita 1280x720) a mostrar uma copia dele. Assim o Mac desenha nitido para o Painel dos PCs.
// O tamanho segue ~/kcu-ecra/ecra-virtual.json ({"w":1908,"h":845}), escrito pelo agente quando alguem abre o ecra:
// o Mac fica com o tamanho exato da janela do browser (enche tudo, sem esticar), como o KCU Janelas faz com as apps.
// Usa o CGVirtualDisplay (API interna do macOS, a mesma das apps de ecras virtuais). Tudo so enquanto este programa
// corre: parado (ou se falhar), o ecra virtual desaparece e o Mac volta sozinho ao ecra de antes.
// Compilar: clang -fobjc-arc -framework Foundation -framework CoreGraphics kcu_ecra_virtual.m -o kcu-ecra-virtual
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>

@interface CGVirtualDisplayDescriptor : NSObject
@property (retain, nonatomic) dispatch_queue_t queue;
@property (retain, nonatomic) NSString *name;
@property (nonatomic) unsigned int maxPixelsWide;
@property (nonatomic) unsigned int maxPixelsHigh;
@property (nonatomic) CGSize sizeInMillimeters;
@property (nonatomic) unsigned int productID;
@property (nonatomic) unsigned int vendorID;
@property (nonatomic) unsigned int serialNum;
@property (copy, nonatomic) void (^terminationHandler)(id, id);
@end
@interface CGVirtualDisplayMode : NSObject
- (instancetype)initWithWidth:(unsigned int)w height:(unsigned int)h refreshRate:(double)r;
@end
@interface CGVirtualDisplaySettings : NSObject
@property (nonatomic) unsigned int hiDPI;
@property (retain, nonatomic) NSArray *modes;
@end
@interface CGVirtualDisplay : NSObject
- (instancetype)initWithDescriptor:(CGVirtualDisplayDescriptor *)d;
- (BOOL)applySettings:(CGVirtualDisplaySettings *)s;
@property (readonly, nonatomic) unsigned int displayID;
@end

static CGVirtualDisplay *ecra;
static unsigned int atualW, atualH;

static void mostrar(const char *quando) {
  CGDirectDisplayID l[16]; uint32_t n = 0;
  CGGetOnlineDisplayList(16, l, &n);
  for (uint32_t i = 0; i < n; i++)
    printf("%s: ecra %u %zux%zu principal=%d espelho-de=%u\n", quando, l[i], CGDisplayPixelsWide(l[i]),
           CGDisplayPixelsHigh(l[i]), CGDisplayIsMain(l[i]), CGDisplayMirrorsDisplay(l[i]));
  fflush(stdout);
}

// o ecra fisico espelha o virtual: o virtual fica o principal. ForAppOnly: desfaz-se sozinho quando isto acaba
static void espelhar(void) {
  CGDirectDisplayID vid = ecra.displayID, l[16]; uint32_t n = 0;
  CGGetOnlineDisplayList(16, l, &n);
  CGDisplayConfigRef c;
  CGBeginDisplayConfiguration(&c);
  for (uint32_t i = 0; i < n; i++)
    if (l[i] != vid && CGDisplayMirrorsDisplay(l[i]) != vid) CGConfigureDisplayMirrorOfDisplay(c, l[i], vid);
  CGError e = CGCompleteDisplayConfiguration(c, kCGConfigureForAppOnly);
  if (e != kCGErrorSuccess) fprintf(stderr, "espelho falhou (%d)\n", e);
}

// tamanho pedido em ecra-virtual.json, ou 1920x1080; so tamanhos razoaveis e pares
static void pedido(unsigned int *w, unsigned int *h) {
  *w = 1920; *h = 1080;
  NSString *f = [NSHomeDirectory() stringByAppendingPathComponent:@"kcu-ecra/ecra-virtual.json"];
  NSData *d = [NSData dataWithContentsOfFile:f];
  if (!d) return;
  NSDictionary *j = [NSJSONSerialization JSONObjectWithData:d options:0 error:nil];
  if (![j isKindOfClass:[NSDictionary class]]) return;
  int pw = [j[@"w"] intValue], ph = [j[@"h"] intValue];
  if (pw >= 1024 && pw <= 2560 && ph >= 576 && ph <= 1600) { *w = pw & ~1; *h = ph & ~1; }
}

static BOOL aplicar(unsigned int w, unsigned int h) {
  CGVirtualDisplaySettings *s = [CGVirtualDisplaySettings new];
  s.hiDPI = 0;
  s.modes = @[[[CGVirtualDisplayMode alloc] initWithWidth:w height:h refreshRate:60]];
  if (![ecra applySettings:s]) { fprintf(stderr, "o macOS recusou o modo %ux%u\n", w, h); return NO; }
  atualW = w; atualH = h;
  return YES;
}

int main(int argc, const char *argv[]) {
  @autoreleasepool {
    CGVirtualDisplayDescriptor *d = [CGVirtualDisplayDescriptor new];
    d.queue = dispatch_get_main_queue();
    d.name = @"KCU Ecra virtual";
    d.maxPixelsWide = 2560;
    d.maxPixelsHigh = 1600;
    d.sizeInMillimeters = CGSizeMake(527, 296);  // como um ecra de 24"
    d.productID = 0x4B45;
    d.vendorID = 0x4B43;
    d.serialNum = 1;
    d.terminationHandler = ^(id a, id b) { fprintf(stderr, "o macOS fechou o ecra virtual\n"); exit(1); };
    ecra = [[CGVirtualDisplay alloc] initWithDescriptor:d];
    if (!ecra) { fprintf(stderr, "nao consegui criar o ecra virtual\n"); return 2; }
    unsigned int w, h;
    pedido(&w, &h);
    if (!aplicar(w, h) && !aplicar(1920, 1080)) return 3;
    sleep(2);  // o ecra novo demora a aparecer
    espelhar();
    sleep(1);
    mostrar("arranque");
    // de segundo a segundo: se pedirem outro tamanho, sai e o launchd (KeepAlive) arranca-o de novo ja com esse
    // tamanho. Mudar o modo com o programa a correr fazia o macOS desfazer o espelho (testado 08/12); arrancar de
    // novo e o caminho que funciona sempre.
    dispatch_source_t t = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, dispatch_get_main_queue());
    dispatch_source_set_timer(t, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC), NSEC_PER_SEC, NSEC_PER_SEC / 10);
    dispatch_source_set_event_handler(t, ^{
      unsigned int nw, nh;
      pedido(&nw, &nh);
      if (nw != atualW || nh != atualH) { printf("pedido %ux%u: a recomecar\n", nw, nh); fflush(stdout); exit(0); }
    });
    dispatch_resume(t);
    // CFRunLoopRun (e nao dispatch_main): so com o ciclo do CoreFoundation o processo recebe as mudancas de ecras;
    // com dispatch_main via um estado antigo e nunca refazia o espelho
    CFRunLoopRun();
  }
}
