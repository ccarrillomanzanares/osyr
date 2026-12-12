################################################################################
#
# drawio — the draw.io editor, offline, for Falken's Diagrams ("open it so I can edit it")
#
################################################################################

# The release's web application (draw.war: a zip of static files and a Java servlet part that is not installed).
# Its name does not carry the version: on a version bump delete dl/drawio/ (the hash check would refuse the old
# file), check the denylist below against the new release, and run Falken's editor test (tests/test_diagrams.py,
# EditorLiveTest, with FALKEN_DRAWIO_DIR set to the trimmed tree).
DRAWIO_VERSION = v32.8.3
DRAWIO_SITE = https://github.com/jgraph/drawio/releases/download/$(DRAWIO_VERSION)
DRAWIO_SOURCE = draw.war
DRAWIO_EXTRA_DOWNLOADS = \
	https://raw.githubusercontent.com/jgraph/drawio/$(DRAWIO_VERSION)/LICENSE
# The code is Apache-2.0; inside the tree, img/, shapes/ and stencils/ carry their own LICENSE (the icon sets: not
# to be used in Atlassian products), and js/libavoid-js its LGPL-2.1 (the connector router). The templates
# (CC-BY-4.0) are not installed.
# The bundled libraries carry no licence file of their own: THIRD-PARTY-NOTICES (this folder) lists them (MathJax,
# ELK, Mermaid, jQuery, DOMPurify, JSZip, pako, CryptoJS, spin.js, Rough.js, perfect-freehand, Bridge.NET).
DRAWIO_LICENSE = Apache-2.0, LGPL-2.1 (libavoid-js), EPL-2.0 (ELK), MIT (Mermaid, jQuery, CryptoJS, spin.js, \
	Rough.js, perfect-freehand), MIT AND Zlib (pako), MIT OR GPL-3.0+ (JSZip), MPL-2.0 OR Apache-2.0 (DOMPurify), \
	icon sets: own terms (img/, shapes/, stencils/LICENSE)
DRAWIO_LICENSE_FILES = LICENSE THIRD-PARTY-NOTICES webapp/img/LICENSE webapp/shapes/LICENSE \
	webapp/stencils/LICENSE webapp/js/libavoid-js/LICENSE

# What the embedded editor (embed=1, proto=json) never loads, or must not: the servlets (WEB-INF), the development
# sources (js/diagramly, js/grapheditor, mxgraph/src: only with dev=1), the viewer and the "integrate" bundles (for
# pages that show diagrams, 40 MB), the storage services (OneDrive, Teams, monday, Atlassian connect, the realtime
# peer library), the plugins (code a URL could ask for), PlantUML (drawn by a remote server), the service worker
# (an offline cache that would outlive the editor), the export pages (for a remote export server), the templates
# (17 MB, the "new diagram" gallery: the editor only opens a diagram that exists), the source maps, and the
# languages other than OSYR's seven (es, en, ca, de, fr, it, pt; dia.txt is English).
DRAWIO_REMOVE = \
	WEB-INF META-INF \
	js/diagramly js/grapheditor mxgraph/src mxgraph/mxClient.js \
	js/integrate.min.js js/viewer.min.js js/viewer-static.min.js js/embed.dev.js \
	js/onedrive js/simplepeer js/plantuml js/export.js js/export-init.js js/open.js js/clear.js \
	service-worker.js service-worker.js.map workbox-*.js workbox-*.js.map \
	onedrive3.html teams.html monday-app-association.json connect plugins \
	export3.html export-fonts.css open.html clear.html templates

define DRAWIO_EXTRACT_CMDS
	mkdir -p $(@D)/webapp
	unzip -q $(DRAWIO_DL_DIR)/$(DRAWIO_SOURCE) -d $(@D)/webapp
	cp $(DRAWIO_DL_DIR)/LICENSE $(@D)/LICENSE
	cp $(DRAWIO_PKGDIR)/THIRD-PARTY-NOTICES $(@D)/THIRD-PARTY-NOTICES
endef

define DRAWIO_BUILD_CMDS
	cd $(@D)/webapp && rm -rf $(DRAWIO_REMOVE)
	find $(@D)/webapp/resources -name 'dia_*.txt' ! -name dia_es.txt ! -name dia_ca.txt ! -name dia_de.txt \
		! -name dia_fr.txt ! -name dia_it.txt ! -name dia_pt.txt ! -name dia_pt-br.txt -delete
	find $(@D)/webapp -name '*.map' -delete
	# OSYR's settings, loaded before and after app.min.js (bootstrap.js loads both on any host that is not
	# draw.io's own): no remote services
	$(INSTALL) -m 0644 $(DRAWIO_PKGDIR)/PreConfig.js $(DRAWIO_PKGDIR)/PostConfig.js $(@D)/webapp/js/
	test -f $(@D)/webapp/index.html -a -f $(@D)/webapp/js/app.min.js -a -f $(@D)/webapp/js/bootstrap.js
endef

define DRAWIO_INSTALL_TARGET_CMDS
	rm -rf $(TARGET_DIR)/usr/share/drawio
	mkdir -p $(TARGET_DIR)/usr/share/drawio
	cp -R $(@D)/webapp/. $(TARGET_DIR)/usr/share/drawio/
	$(INSTALL) -m 0644 $(@D)/LICENSE $(TARGET_DIR)/usr/share/drawio/LICENSE
	$(INSTALL) -m 0644 $(@D)/THIRD-PARTY-NOTICES $(TARGET_DIR)/usr/share/drawio/THIRD-PARTY-NOTICES
	find $(TARGET_DIR)/usr/share/drawio -type d -exec chmod 0755 {} +
	find $(TARGET_DIR)/usr/share/drawio -type f -exec chmod 0644 {} +
endef

$(eval $(generic-package))
